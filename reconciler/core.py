# SPDX-License-Identifier: Apache-2.0
"""Durable authority records and scoped inference."""

from contextlib import closing
import json
import math
import sqlite3
import time


KEY_FIELDS = ("grant", "generation", "operation", "scope")
TERMINAL = {"observed-effective", "failed", "cancelled"}


def key_of(item):
    return {field: item[field] for field in KEY_FIELDS}


def encoded(item):
    return json.dumps(item, sort_keys=True, allow_nan=False, separators=(",", ":"))


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def validate_spec(spec):
    require(all(isinstance(v, str) and v for v in key_of(spec).values()), "empty authority key")
    require(spec["intended"] in {"active", "retired", "unresolved"}, "invalid intent")
    require(isinstance(spec["subject"], str) and spec["subject"], "missing subject")
    require(set(spec) <= set(KEY_FIELDS) | {"intended", "subject", "paths", "coverage", "gates",
                                          "dependencies", "rotation_sources", "issuer_gate"}, "unknown declaration field")
    coverage = spec["coverage"]
    require(isinstance(coverage["complete"], bool) and bool(coverage["envelope"]), "missing coverage envelope")
    paths = spec["paths"]
    gates = spec["gates"]
    require(isinstance(paths, list) and paths and all(isinstance(p, list) and p and set(p) <= gates.keys()
                                                     for p in paths), "invalid operation paths")
    issuer = spec.get("issuer_gate")
    require(issuer is None or issuer in gates and all(issuer not in path for path in paths),
            "issuer evidence must use a separate gate")
    common = coverage.get("common_fence")
    require(common is None or all(common in path for path in paths), "common fence missing from a declared path")
    for gate in gates.values():
        require(gate["instance"] and gate["sources"] and len(set(gate["sources"])) == len(gate["sources"]),
                "invalid instance or source binding")
        require(isinstance(gate["max_age"], (float, int)) and math.isfinite(gate["max_age"])
                and gate["max_age"] > 0, "invalid freshness window")
        require(not set(gate) - {"instance", "sources", "max_age", "target", "correction"},
                "unknown gate declaration field")
    return spec


class Ledger:
    def __init__(self, path):
        self.connection = sqlite3.connect(path, timeout=10)
        try:
            self.connection.execute("PRAGMA journal_mode = WAL")
            self.connection.execute("PRAGMA foreign_keys = ON")
            self.connection.executescript("""
                CREATE TABLE IF NOT EXISTS revisions (
                    id INTEGER PRIMARY KEY, authority_key TEXT NOT NULL,
                    declared_at REAL NOT NULL, body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS revisions_key ON revisions(authority_key, id);
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY, revision INTEGER NOT NULL REFERENCES revisions,
                    time REAL NOT NULL, kind TEXT NOT NULL, action TEXT, body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS events_revision ON events(revision, id);
                CREATE INDEX IF NOT EXISTS events_action ON events(action, id);
            """)
        except Exception:
            self.connection.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return closing(self.connection).__exit__(*exc)

    def register(self, spec):
        validate_spec(spec)
        with self.connection:
            result = self.connection.execute(
                "INSERT INTO revisions(authority_key, declared_at, body) VALUES(?,?,?)",
                (encoded(key_of(spec)), time.time(), encoded(spec)),
            )
        return result.lastrowid

    def intent(self, key):
        row = self.connection.execute(
            "SELECT id, body FROM revisions WHERE authority_key = ? ORDER BY id DESC LIMIT 1",
            (encoded(key_of(key)),),
        ).fetchone()
        if row is None:
            raise ValueError("unknown authority key")
        return row[0], json.loads(row[1])

    def keys(self):
        return [json.loads(row[0]) for row in self.connection.execute(
            "SELECT DISTINCT authority_key FROM revisions ORDER BY authority_key"
        )]

    def revisions(self, key):
        return [{"revision": row[0], "declared_at": row[1], "declaration": json.loads(row[2])}
                for row in self.connection.execute(
                    "SELECT id, declared_at, body FROM revisions WHERE authority_key=? ORDER BY id",
                    (encoded(key_of(key)),),
                )]

    def record(self, revision, kind, data, action=None):
        with self.connection:
            result = self.connection.execute(
                "INSERT INTO events(revision, time, kind, action, body) VALUES(?,?,?,?,?)",
                (revision, time.time(), kind, action, encoded(data)),
            )
        return result.lastrowid

    def events(self, revision=None, action=None):
        if action is not None:
            rows = self.connection.execute(
                "SELECT id, revision, time, kind, action, body FROM events WHERE action=? ORDER BY id", (action,)
            )
        else:
            rows = self.connection.execute(
                "SELECT id, revision, time, kind, action, body FROM events WHERE revision=? ORDER BY id", (revision,)
            )
        return [{"id": i, "revision": rev, "time": at, "kind": kind, "action": aid, "data": json.loads(body)}
                for i, rev, at, kind, aid, body in rows]

    def pending_dispatches(self):
        return self.connection.execute("""
            SELECT dispatch.action, dispatch.revision FROM events dispatch
            WHERE dispatch.kind = 'dispatching'
              AND NOT EXISTS (
                SELECT 1 FROM events later WHERE later.action = dispatch.action AND later.id > dispatch.id
              )
        """).fetchall()


def _valid_until(expiry, now):
    return type(expiry) in (int, float) and math.isfinite(expiry) and now <= expiry


def gate_evidence(spec, gate, reports, now):
    rule = spec["gates"][gate]
    latest = {}
    conflicts = set()
    for report in reports:
        source = report.get("source")
        if report.get("gate") != gate or source not in rule["sources"]:
            continue
        at = report.get("observed_at")
        if isinstance(at, (int, float)) and math.isfinite(at):
            previous = latest.get(source)
            if previous is None or at > previous["observed_at"]:
                latest[source] = report
                conflicts.discard(source)
            elif at == previous["observed_at"] and report != previous:
                conflicts.add(source)

    signals = []
    traces = {}
    for source in rule["sources"]:
        report = latest.get(source)
        if report is None:
            traces[source] = "missing"
        elif source in conflicts:
            traces[source] = "conflicting-same-time"
        elif any(report.get(k) != spec[k] for k in KEY_FIELDS):
            traces[source] = "wrong-authority-key"
        elif report.get("instance") != rule["instance"]:
            traces[source] = "wrong-instance"
        elif report.get("target", {}) != rule.get("target", {}):
            traces[source] = "wrong-target"
        elif not 0 <= now - report["observed_at"] <= rule["max_age"] or (
            "valid_until" in report and not _valid_until(report["valid_until"], now)
        ):
            traces[source] = "stale-or-future"
        elif type(report.get("state")) is not bool:
            traces[source] = "unavailable"
        else:
            traces[source] = "open" if report["state"] else "blocked"
            signals.append(report["state"])
    if conflicts or len(set(signals)) > 1:
        return {"state": None, "reason": "contradiction", "sources": traces}
    return {"state": signals[0] if signals else None,
            "reason": "established" if signals else "insufficient-evidence", "sources": traces}


def assess(spec, reports, now=None):
    now = time.time() if now is None else now
    evidence = {gate: gate_evidence(spec, gate, reports, now) for gate in spec["gates"]}
    states = {gate: result["state"] for gate, result in evidence.items()}
    paths = [set(path) for path in spec["paths"]]
    path_states = [
        "blocked" if any(states[gate] is False for gate in path)
        else "open" if len(path) == 1 and all(states[gate] is True for gate in path)
        else "unresolved"
        for path in paths
    ]
    coverage = spec["coverage"]
    fence = coverage.get("common_fence")
    blockers = sorted(gate for gate in set.intersection(*paths) if states[gate] is False)
    open_gates = sorted(next(iter(path)) for path, state in zip(paths, path_states) if state == "open")
    witness = None
    if open_gates:
        verdict, basis, witness = "exercisable", "known-open-path", open_gates[0]
    elif states.get(fence) is False:
        verdict, basis, witness = "closed", "declared-common-fence", fence
    elif coverage["complete"] and blockers:
        verdict, basis, witness = "closed", "all-covered-paths-blocked", blockers[0]
    else:
        verdict = "unresolved"
        basis = "insufficient-evidence-or-coverage"
        if (coverage["complete"] and all(state == "blocked" for state in path_states)
                or any(all(states[gate] is True for gate in path) for path in paths)):
            basis = "joint-validity-unestablished"
    issuer = evidence.get(spec.get("issuer_gate"), {}).get("state")
    legitimacy = "current" if issuer is True else "invalid" if issuer is False else "unresolved"
    return {
        **key_of(spec), "effective": verdict, "legitimacy": legitimacy, "basis": basis, "gates": evidence,
        "paths": [{"gates": p, "state": st} for p, st in zip(spec["paths"], path_states)],
        "declared_intent": spec["intended"], "coverage": coverage,
        "witness_gate": witness,
        "coherence_limit": "effective verdict describes one gate sample, with no claim of continuing validity",
        "assessed_at": now,
    }


def obligations(events):
    result = {}
    for entry in events:
        if entry["kind"] == "obligation":
            result[entry["data"]["name"]] = entry["data"]
    return list(result.values())
