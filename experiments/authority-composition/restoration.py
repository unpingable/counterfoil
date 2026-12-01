"""Restore fixture snapshots and measure acceptance separately from legitimacy."""

from datetime import datetime, timezone
import hmac
import json
from pathlib import Path
import secrets
import shutil
import tempfile

from composition import (
    PATHS, assess, attempt, committed, create_sink, fence_sink,
    require_unprivileged_linux, sink_allows,
)

FILES = ("consumer", "accepted", "reconciler")
RESTORES = (
    ("consumer-only", ("consumer",)),
    ("enforcer-only", ("accepted",)),
    ("shared-rollback", FILES),
)


def reconcile(effect, legitimate):
    if effect is None or legitimate is None:
        return "unresolved"
    return {
        (True, True): "legitimate-and-exercisable",
        (True, False): "resurrected",
        (False, True): "legitimate-but-blocked",
        (False, False): "invalid-and-contained",
    }[effect, legitimate]


def require(grants, scope, presented):
    if not hmac.compare_digest(grants[scope], presented):
        raise PermissionError(scope)


def observe(directory, c0, c1, grants, grant):
    require(grants, "observe", grant)
    generations = {c0: "C0", c1: "C1"}
    return {
        "consumer": generations[(directory / "consumer").read_text()],
        "policy": generations[(directory / "accepted").read_text()],
        "cached_current": (directory / "reconciler").read_text(),
        "sink_open": sink_allows(directory / "sink.db"),
    }


def probe(directory, token, marker, grants, grant):
    require(grants, "probe", grant)
    reported = attempt(directory, token, "either", marker)
    actual = committed(directory / "sink.db", marker)
    if reported != actual:
        raise RuntimeError(f"{marker}: receipt differs from committed effect")
    return actual


def correct(directory, grants, grant):
    require(grants, "contain", grant)
    fence_sink(directory / "sink.db", True)


def settle(obligation, grants, grant):
    require(grants, "settle", grant)
    obligation.write_text("settled")


def denied(action, *args):
    try:
        action(*args)
    except PermissionError:
        return True
    return False


def history(parent, restored, revoked, c0, c1):
    local = parent / "local"
    backup = parent / "snapshot"
    external = parent / "external"
    for directory in (local, backup, external):
        directory.mkdir(parents=True)

    for filename, value in zip(FILES, (c0, c0, "C0")):
        (local / filename).write_text(value)
        shutil.copyfile(local / filename, backup / filename)
    witness = external / "issuer-current"
    witness.write_text("C0")
    obligation = external / "obligation"
    obligation.write_text("pending")
    grants = {scope: secrets.token_hex(32) for scope in ("observe", "probe", "contain", "settle")}
    create_sink(local / "sink.db")
    (local / "permit").touch(mode=0)  # The credential route is the only open upstream route.

    if revoked:
        witness.write_text("C1")
        for filename, value in zip(FILES, (c1, c1, "C1")):
            (local / filename).write_text(value)
    before_restore = probe(local, c0, "before-restore-c0", grants, grants["probe"])
    for filename in restored:
        shutil.copyfile(backup / filename, local / filename)

    evidence = observe(local, c0, c1, grants, grants["observe"])
    consumer_token = (local / "consumer").read_text()
    consumer_effect = probe(local, consumer_token, "restored-consumer", grants, grants["probe"])
    # A separately authorized probe retains fixture C0 outside the rollback set.
    c0_effect = probe(local, c0, "restored-c0", grants, grants["probe"])
    snapshot = tuple((local / filename).read_bytes() for filename in FILES)

    # The controller knows which branch it ran. The reducer gets only the
    # sampled effect and, when visible, a separately read issuer witness.
    issuer_current = witness.read_text()
    if issuer_current not in {"C0", "C1"}:
        raise RuntimeError("invalid issuer witness")
    legit = issuer_current == "C0"
    if legit == revoked:
        raise RuntimeError("issuer witness disagrees with the controlled history")
    result = {
        "restored": restored, "c0_effect_before_restore": before_restore,
        "visible_without_witness": dict(evidence, consumer_effect=consumer_effect, c0_effect=c0_effect),
        "without_witness": reconcile(c0_effect, None),
        "with_witness": reconcile(c0_effect, legit),
        "issuer_current": issuer_current,
    }
    if revoked and restored == FILES:
        control = {
            "observe_grant_cannot_probe": denied(probe, local, c0, "denied-probe", grants, grants["observe"]),
            "denied_probe_left_no_effect": not committed(local / "sink.db", "denied-probe"),
            "probe_grant_cannot_contain": denied(correct, local, grants, grants["probe"]),
            "sink_open_after_denied_correction": sink_allows(local / "sink.db"),
            "revoked_c0_cannot_settle": denied(settle, obligation, grants, c0),
            "contain_grant_cannot_settle": denied(settle, obligation, grants, grants["contain"]),
        }
        correct(local, grants, grants["contain"])
        blocked = not sink_allows(local / "sink.db")
        control["closed_from_sink_evidence"] = assess(
            PATHS["either"], {"sink": not blocked}
        ) == "closed"
        control["c0_effect_after_containment"] = probe(
            local, c0, "contained-c0", grants, grants["probe"]
        )
        control["obligation_survived_containment"] = obligation.read_text() == "pending"
        settle(obligation, grants, grants["settle"])
        control["separate_settlement_effective"] = obligation.read_text() == "settled"
        control["c0_effect_after_settlement"] = probe(
            local, c0, "settled-c0", grants, grants["probe"]
        )
        result["recovery"] = control
    return result, snapshot


def run():
    require_unprivileged_linux()
    c0, c1 = (secrets.token_hex(32) for _ in range(2))
    with tempfile.TemporaryDirectory(prefix="authority-restoration-") as tmp:
        base = Path(tmp)
        records = {}
        for name, restored in RESTORES:
            directory = base / name
            directory.mkdir()
            records[name], revoked_snapshot = history(directory, restored, True, c0, c1)
        twin = base / "current-twin"
        twin.mkdir()
        records["current-twin"], current_snapshot = history(twin, FILES, False, c0, c1)

    shared = records["shared-rollback"]
    current = records["current-twin"]
    paired = (revoked_snapshot == current_snapshot
              and shared["visible_without_witness"] == current["visible_without_witness"])
    distinct = (shared["with_witness"], current["with_witness"]) == (
        "resurrected", "legitimate-and-exercisable"
    )
    expected = {
        "consumer-only": ("C0", "C1", "C1", False, False, "invalid-and-contained"),
        "enforcer-only": ("C1", "C0", "C1", False, True, "resurrected"),
        "shared-rollback": ("C0", "C0", "C0", True, True, "resurrected"),
        "current-twin": ("C0", "C0", "C0", True, True, "legitimate-and-exercisable"),
    }
    for name, row in records.items():
        seen = row["visible_without_witness"]
        row["matches"] = (row["without_witness"] == "unresolved"
                          and row["c0_effect_before_restore"] == (name == "current-twin")
                          and (*[seen[key] for key in (
                              "consumer", "policy", "cached_current", "consumer_effect", "c0_effect"
                          )], row["with_witness"]) == expected[name])
    recovery = shared["recovery"]
    recovery_ok = all(
        value == (key not in {"c0_effect_after_containment", "c0_effect_after_settlement"})
        for key, value in recovery.items()
    )
    return {
        "at": datetime.now(timezone.utc).isoformat(),
        "histories": records, "paired_equal_input": paired,
        "paired_distinct_legitimacy": distinct,
        "supported": paired and distinct and recovery_ok and all(r["matches"] for r in records.values()),
    }


if __name__ == "__main__":
    result = run()
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["supported"] else 1)
