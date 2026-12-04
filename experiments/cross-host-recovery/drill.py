"""Run the dispatch and recovery path against a disposable remote receipt fixture."""

import argparse
from pathlib import Path
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory

from counterfoil.core import Ledger
from counterfoil.service import binding, dispatch, observe, plan, recover, verify


WORKER = """
import json
from pathlib import Path
import sqlite3
import sys
import time

message = json.load(sys.stdin)
identity = {k: v for k, v in message.items() if k not in ("mode", "request_id")}
effect = Path("target")
if message["mode"] == "observe":
    print(json.dumps({"binding": identity, "source": "observer",
                      "actual_instance": message["instance"], "measurement": "pg-session",
                      "state": effect.exists()}))
else:
    with sqlite3.connect("receipts") as db:
        db.execute("CREATE TABLE IF NOT EXISTS accepted(id TEXT PRIMARY KEY)")
        db.execute("INSERT INTO accepted VALUES (?)", (message["request_id"],))
    effect.unlink()
    print("ready", flush=True)
    time.sleep(3)
    print(json.dumps({"binding": identity, "source": "corrector",
                      "request_id": message["request_id"], "status": "accepted"}), flush=True)
"""

CUT_REPLY = r"""
from pathlib import Path
import subprocess
import sys

child = subprocess.Popen(sys.argv[2:], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
try:
    child.stdin.write(sys.stdin.read())
    child.stdin.close()
    if child.stdout.readline() != "ready\n":
        raise SystemExit("missing remote fixture receipt")
finally:
    child.terminate()
    child.wait(timeout=5)
# The actual reply did not cross the disconnected SSH channel.
Path(sys.argv[1]).write_text("cut")
sys.exit(74)
"""


def drill(host):
    ssh = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
           "-o", "ForwardAgent=no", "-o", "ConnectTimeout=5", "--", host]

    def remote(command, data=None):
        return subprocess.run(ssh + [command], input=data, capture_output=True, text=True,
                              timeout=15, check=True).stdout.strip()

    directory = remote('mktemp -d "$HOME/counterfoil-recovery.XXXXXX"')
    path = shlex.quote(directory)
    files = "worker.py target receipts"
    try:
        remote(f"cd {path} && umask 077 && cat > worker.py && touch target", WORKER)
        setup = f"cd {path} && "
        key = {"grant": "synthetic-recovery", "generation": "C0", "operation": "test", "scope": "fixture"}
        item = dict(key, intended="retired", subject="fixture", paths=[["session"]],
                    coverage={"complete": True, "envelope": "synthetic effect file"},
                    gates={"session": {"instance": "synthetic/1", "sources": ["observer"],
                                       "max_age": 60, "correction": "terminate-session"}})
        worker = ssh + [f"{setup}python3 worker.py"]
        config = {"sources": {"observer": {"argv": worker}}, "correction": {
            "source": "corrector", "argv": [],
            "allow": [{"kind": "terminate-session", "binding": binding(item, "session")}],
        }}
        with TemporaryDirectory(prefix="counterfoil-recovery-") as local:
            ledger = Path(local) / "ledger"
            cut = Path(local) / "transport-cut"
            config["correction"]["argv"] = [sys.executable, "-c", CUT_REPLY, str(cut), *worker]
            with Ledger(ledger) as db:
                revision = db.register(item)
                observe(db, revision, item, config)
                action = plan(db, revision, item, "session")
                assert dispatch(db, config, action) == "unresolved"
            assert cut.read_text() == "cut"
            query = ('import sqlite3, sys; db=sqlite3.connect("file:receipts?mode=ro", uri=True); '
                     'assert db.execute("SELECT id FROM accepted").fetchall() == [(sys.argv[1],)]')
            remote(f"{setup}test ! -e target && python3 -c {shlex.quote(query)} {shlex.quote(action)}")
            print("Remote effect and receipt survived loss of the correction reply.", flush=True)
            # Roll back only the remote fixture's receipt and target. Each SSH
            # invocation starts a fresh worker process.
            remote(f"{setup}rm -- receipts && touch target")
            with Ledger(ledger) as db:
                assert not recover(db)
                try:
                    dispatch(db, config, action)
                except ValueError as error:
                    assert str(error) == "action already dispatched or resolved"
                else:
                    raise AssertionError("the orchestrator replayed a request")
                assert verify(db, config, action) == "unresolved"
                remote(f"{setup}test ! -e receipts && test -f target && rm -- target")
                assert verify(db, config, action) == "observed-effective"
                assert db.events(action=action)[-1]["data"]["attribution"] == "unestablished"
                remote(f"{setup}test ! -e receipts")
            print("Receipt rollback and target restoration did not cause replay. An independent"
                  " fixture change verified absence without attribution.", flush=True)
    finally:
        remote(f"cd {path} && rm -f -- {files} && cd / && rmdir -- {path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture_host", help="Approved disposable fixture host with a pinned SSH host key")
    drill(parser.parse_args().fixture_host)
