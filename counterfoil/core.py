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
                                          "dependencies", "rotation_sources", "issuer_gate", "joint_source", "inventory"}, "unknown declaration field")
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
    if "joint_source" in spec:
        rule = spec["joint_source"]
        require(isinstance(rule, dict) and set(rule) == {"source", "instance", "max_age"}
                and all(isinstance(rule[k], str) and rule[k] for k in ("source", "instance"))
                and finite(rule["max_age"]) and rule["max_age"] > 0, "invalid joint source")
        require(all(rule["source"] not in gate["sources"] for gate in gates.values())
                and rule["source"] not in spec.get("rotation_sources", []),
                "joint source must have a dedicated worker")
    if "inventory" in spec:
        inventory = spec["inventory"]
        require(isinstance(inventory, dict), "invalid inventory")
        kind = inventory.get("kind", "postgresql")
        require(kind in ("postgresql", "redis"), "unsupported inventory backend")
        fields = ("source", "instance", "role", "database") if kind == "postgresql" else ("source", "instance", "role")
        require(set(inventory) - {"kind"} == {*fields, "max_age"}
                and all(isinstance(inventory[k], str) and inventory[k] for k in fields)
                and finite(inventory["max_age"]) and inventory["max_age"] > 0, "invalid inventory binding")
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
                CREATE INDEX IF NOT EXISTS events_retirement ON events(id)
                    WHERE kind IN ('retirement-start', 'retirement-transition');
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

    def retirement_events(self):
        rows = self.connection.execute("""
            SELECT e.id, e.revision, r.authority_key, e.body
            FROM events e JOIN revisions r ON r.id = e.revision
            WHERE e.kind IN ('retirement-start', 'retirement-transition') ORDER BY e.id
        """)
        return [(event_id, revision, json.loads(key), json.loads(body))
                for event_id, revision, key, body in rows]

    def pending_dispatches(self):
        return self.connection.execute("""
            SELECT dispatch.action, dispatch.revision FROM events dispatch
            WHERE dispatch.kind = 'dispatching'
              AND NOT EXISTS (
                SELECT 1 FROM events later WHERE later.action = dispatch.action AND later.id > dispatch.id
              )
        """).fetchall()


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _valid_until(expiry, now):
    return finite(expiry) and now <= expiry


def gate_evidence(spec, gate, reports, now, *, measurement=None):
    rule = spec["gates"][gate]
    latest = {}
    conflicts = set()
    for report in reports:
        source = report.get("source")
        if report.get("gate") != gate or source not in rule["sources"]:
            continue
        at = report.get("observed_at")
        if finite(at):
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
        elif measurement is not None and report.get("measurement") != measurement:
            traces[source] = "wrong-measurement"
        else:
            traces[source] = "open" if report["state"] else "blocked"
            signals.append(report["state"])
    if conflicts or len(set(signals)) > 1:
        return {"state": None, "reason": "contradiction", "sources": traces}
    return {"state": signals[0] if signals else None,
            "reason": "established" if signals else "insufficient-evidence", "sources": traces}


def joint_binding(spec):
    names = sorted({gate for path in spec["paths"] for gate in path})
    return {
        **key_of(spec),
        "instance": spec["joint_source"]["instance"],
        "gates": {name: {"instance": spec["gates"][name]["instance"],
                         "target": spec["gates"][name].get("target", {})} for name in names},
        "paths": spec["paths"],
        "coverage": spec["coverage"],
    }


def joint_evidence(spec, records, reports, now, prior, declared_at):
    rule = spec["joint_source"]
    candidates = [r for r in records if r.get("source") == rule["source"] and finite(r.get("observed_at"))]
    if not candidates:
        return {"reason": "missing"}
    latest_time = max(r["observed_at"] for r in candidates)
    latest = [r for r in candidates if r["observed_at"] == latest_time]
    sample = latest[0]
    if any(r != sample for r in latest):
        return {"reason": "conflicting-same-time"}
    if sample.get("error") == "observation-unavailable":
        return {"reason": "unavailable"}
    binding = joint_binding(spec)
    if sample.get("binding") != binding or sample.get("instance") != rule["instance"]:
        return {"reason": "wrong-binding-or-instance"}
    sequence = sample.get("sequence")
    captured = sample.get("captured_at")
    if type(sequence) is not int or sequence < 0 or not finite(captured):
        return {"reason": "unavailable"}
    bound = [r for r in (*candidates, *prior)
             if r.get("source") == rule["source"] and r.get("binding") == binding
             and r.get("instance") == rule["instance"] and type(r.get("sequence")) is int]
    if sequence < max(r["sequence"] for r in bound):
        return {"reason": "sequence-regressed"}
    states = sample.get("states")
    if any((r.get("captured_at"), r.get("states")) != (captured, states)
           for r in bound if r["sequence"] == sequence):
        return {"reason": "conflicting-sequence"}
    if not declared_at <= captured <= latest_time <= now or now - captured > rule["max_age"]:
        return {"reason": "stale-or-future"}
    if any(r["sequence"] < sequence and finite(r.get("captured_at")) and r["captured_at"] > captured
           for r in bound):
        return {"reason": "capture-time-regressed"}
    if states is None:
        return {"reason": "invalidated"}
    if not isinstance(states, dict) or states.keys() != binding["gates"].keys() or any(
        type(state) is not bool for state in states.values()
    ):
        return {"reason": "invalid-gate-set"}
    for report in reports:
        at, gate = report.get("observed_at"), report.get("gate")
        if not finite(at) or not captured <= at <= now or gate not in states:
            continue
        evidence = gate_evidence(spec, gate, [report], at)
        if evidence["state"] is not None and evidence["state"] != states[gate]:
            return {"reason": "superseded-by-gate-evidence"}
    return {"reason": "established", "sequence": sequence, "captured_at": captured, "states": states}


def assess(spec, reports, now=None, *, joint=(), prior_joint=(), declared_at=0):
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
    coordinated = None
    if "joint_source" in spec:
        coordinated = joint_evidence(spec, joint, reports, now, prior_joint, declared_at)
    if coordinated and "states" in coordinated:
        together = coordinated["states"]
        joint_paths = ["blocked" if any(not together[gate] for gate in path) else "open" for path in paths]
        if "open" in joint_paths:
            verdict, basis, witness = "exercisable", "joint-observation", None
        elif coverage["complete"] or together.get(fence) is False:
            verdict, basis, witness = "closed", "joint-observation", None
        if basis == "joint-observation":
            path_states = joint_paths
    issuer = evidence.get(spec.get("issuer_gate"), {}).get("state")
    legitimacy = "current" if issuer is True else "invalid" if issuer is False else "unresolved"
    return {
        **key_of(spec), "effective": verdict, "legitimacy": legitimacy, "basis": basis, "gates": evidence,
        "paths": [{"gates": p, "state": st} for p, st in zip(spec["paths"], path_states)],
        "declared_intent": spec["intended"], "coverage": coverage,
        "witness_gate": witness,
        **({"joint": coordinated} if coordinated is not None else {}),
        "coherence_limit": (
            "effective verdict describes the coordinated capture, with no claim of continuing validity"
            if basis == "joint-observation" else
            "effective verdict describes one gate sample, with no claim of continuing validity"
        ),
        "assessed_at": now,
    }


def obligations(events):
    result = {}
    for entry in events:
        if entry["kind"] == "obligation":
            result[entry["data"]["name"]] = entry["data"]
    return list(result.values())
