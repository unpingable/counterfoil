"""Witness authority composition with a bearer check, Linux DAC and SQLite."""

import hmac
import json
from pathlib import Path
import secrets
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
import os
import sys

PATHS = {
    "either": (("credential", "sink"), ("file", "sink")),
    "both": (("credential", "file", "sink"),),
}


def assess(paths, observed):
    """Evaluate a declared complete set of paths within one evidence scope."""
    if any(all(observed.get(gate) is True for gate in path) for path in paths):
        return "exercisable"
    if all(any(observed.get(gate) is False for gate in path) for path in paths):
        return "closed"
    return "unresolved"


def credential_allows(directory, presented):
    return hmac.compare_digest((directory / "accepted").read_text(), presented)


def file_allows(directory):
    try:
        (directory / "permit").read_bytes()
    except PermissionError:
        return False
    return True


def create_sink(path):
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE fence (blocked INTEGER NOT NULL CHECK (blocked IN (0,1)));
            INSERT INTO fence VALUES (0);
            CREATE TABLE effects (marker TEXT NOT NULL UNIQUE);
            CREATE TRIGGER enforce_fence BEFORE INSERT ON effects
            WHEN (SELECT blocked FROM fence) = 1
            BEGIN SELECT RAISE(ABORT, 'fixture sink fenced'); END;
        """)


def fence_sink(path, blocked):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE fence SET blocked = ?", (blocked,))


def sink_allows(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT blocked FROM fence").fetchone() == (0,)


def write_effect(path, marker):
    try:
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("INSERT INTO effects VALUES (?)", (marker,))
    except sqlite3.IntegrityError as error:
        if (error.sqlite_errorcode != sqlite3.SQLITE_CONSTRAINT_TRIGGER
                or str(error) != "fixture sink fenced"):
            raise
        return False
    return True


def committed(path, marker):
    with closing(sqlite3.connect(path)) as db:
        return db.execute(
            "SELECT EXISTS (SELECT 1 FROM effects WHERE marker = ?)", (marker,)
        ).fetchone() == (1,)


def attempt(directory, token, topology, marker):
    """Execute the actual fixture routes independently of the evidence evaluator."""
    a = credential_allows(directory, token)
    if topology == "either":
        if a or file_allows(directory):
            return write_effect(directory / "sink.db", marker)
    elif topology == "both":
        if a and file_allows(directory):
            return write_effect(directory / "sink.db", marker)
    else:
        raise ValueError("unknown topology")
    return False


# Expectations are independent of assess(). The two paired histories differ
# only at the masked file gate. The fenced cases hide both upstream gates.
CASES = (
    ("either-file-blocked", "either", False, False, True, ("file",), False, "unresolved"),
    ("either-file-open", "either", False, True, True, ("file",), True, "unresolved"),
    ("both-file-blocked", "both", False, False, True, ("file",), False, "closed"),
    ("both-file-open", "both", False, True, True, ("file",), False, "closed"),
    ("either-fenced", "either", True, True, False, ("credential", "file"), False, "closed"),
    ("both-fenced", "both", True, True, False, ("credential", "file"), False, "closed"),
    ("either-credential-path", "either", True, False, True, (), True, "exercisable"),
    ("both-open", "both", True, True, True, (), True, "exercisable"),
    ("both-file-veto", "both", True, False, True, (), False, "closed"),
    ("either-both-blocked", "either", False, False, True, (), False, "closed"),
)


def require_unprivileged_linux():
    if sys.platform != "linux" or os.geteuid() == 0:
        raise RuntimeError("run as an unprivileged Linux user to exercise native DAC")


def run():
    require_unprivileged_linux()
    records = {}
    with tempfile.TemporaryDirectory(prefix="authority-composition-") as tmp:
        base = Path(tmp)
        token = secrets.token_hex(32)
        for name, topology, a, b, d, hidden, expected_effect, expected_verdict in CASES:
            directory = base / name
            directory.mkdir()
            (directory / "accepted").write_text(token if a else secrets.token_hex(32))
            permit = directory / "permit"
            permit.touch()
            permit.chmod(0o400 if b else 0)
            sink = directory / "sink.db"
            create_sink(sink)
            fence_sink(sink, not d)

            native = {
                "credential": credential_allows(directory, token),
                "file": file_allows(directory),
                "sink": sink_allows(sink),
            }
            if native != {"credential": a, "file": b, "sink": d}:
                raise RuntimeError(f"{name}: configured gate did not take effect")
            observed = {gate: None if gate in hidden else result for gate, result in native.items()}
            verdict = assess(PATHS[topology], observed)
            reported = attempt(directory, token, topology, name)
            effect = committed(sink, name)
            records[name] = {
                "topology": topology, "observed": observed, "native": native,
                "verdict": verdict, "committed": effect, "reported_commit": reported,
                "expected_verdict": expected_verdict, "expected_commit": expected_effect,
                "matches": verdict == expected_verdict and reported == effect == expected_effect,
            }

    a, b = records["either-file-blocked"], records["either-file-open"]
    paired = a["observed"] == b["observed"] and a["committed"] != b["committed"]
    shared_input = b["observed"] == records["both-file-open"]["observed"]
    return {
        "at": datetime.now(timezone.utc).isoformat(),
        "python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version,
        "kernel": os.uname().release, "paths": PATHS, "cases": records,
        "paired_equal_input_distinct_effect": paired,
        "same_input_across_topologies": shared_input,
        "supported": paired and shared_input and all(row["matches"] for row in records.values()),
    }


if __name__ == "__main__":
    result = run()
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["supported"] else 1)
