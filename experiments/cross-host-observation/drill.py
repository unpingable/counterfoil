"""Exercise observation timeout and recovery across two SSH-connected hosts."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from io import BytesIO
import json
import shlex
import subprocess
import re
import tarfile
import time

from counterfoil.core import Ledger
from counterfoil.service import binding, observe, status

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("worker_host", help="SSH host with a pinned host key and approved access")
args = parser.parse_args()
ssh = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ForwardAgent=no",
       "-o", "ConnectTimeout=5", "--", args.worker_host]
def remote(command, **kwargs):
    return subprocess.run(ssh + [command], check=True, capture_output=True, **kwargs).stdout

key = dict(grant="cross-host", generation="C0", operation="fixture-operation", scope="disposable")
spec = dict(key, subject="fixture", intended="active", paths=[["witness"]],
            coverage=dict(complete=True, envelope="issuer assertion fixture"),
            gates=dict(witness=dict(instance="fixture-1", max_age=60, sources=["worker-host"])))
remote_dir = remote('mktemp -d "$HOME/authority-cross-host.XXXXXX"').decode().strip()
if not re.fullmatch(r"/[^\n]+/authority-cross-host\.[a-zA-Z0-9]+", remote_dir):
    raise SystemExit("unexpected remote fixture path")
quoted = shlex.quote(remote_dir)
files = ("counterfoil/__init__.py", "counterfoil/core.py", "counterfoil/discovery.py", "counterfoil/worker.py")
try:
    stream = BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for path in files:
            archive.add(path)
    remote(f"tar -xf - -C {quoted}", input=stream.getvalue())
    worker = dict(source="worker-host", mode="observe", kind="file-issuer",
                  backend={"file": f"{remote_dir}/witness.json"}, allow=[binding(spec, "witness")])
    remote(f"umask 077; cat > {quoted}/config.json", input=json.dumps(worker).encode())

    def witness(instance):
        data = dict(key=key, instance=instance, current=True, valid_until=time.time()+600)
        remote(f"umask 077; cat > {quoted}/witness.next && mv {quoted}/witness.next {quoted}/witness.json",
               input=json.dumps(data).encode())

    command = f"cd {quoted} && PYTHONDONTWRITEBYTECODE=1 python3 -m counterfoil.worker config.json"
    with TemporaryDirectory(prefix="authority-cross-host-") as folder:
        path = Path(folder) / "state"
        with Ledger(path) as db:
            revision = db.register(spec)

        def cycle(remote_command, expected, reason):
            config = {"sources": {"worker-host": {"argv": ssh + [remote_command]}}}
            with Ledger(path) as db:
                observe(db, revision, spec, config)
                assessment = status(db, revision, spec)
                trace = assessment["gates"]["witness"]["sources"]["worker-host"]
                assert (assessment["effective"], trace) == (expected, reason), assessment
                print(json.dumps({"effective": expected, "source_trace": reason}), flush=True)

        print(json.dumps({"observer_host": subprocess.check_output(["hostname"], text=True).strip(),
                          "worker_host": remote("hostname").decode().strip()}), flush=True)
        witness("fixture-1")
        cycle(command, "exercisable", "open")
        cycle("sleep 13", "unresolved", "unavailable")
        witness("fixture-2")
        cycle(command, "unresolved", "wrong-instance")
        witness("fixture-1")
        cycle(command, "exercisable", "open")
finally:
    names = (*files, "config.json", "witness.json", "witness.next")
    remote(f"cd {quoted} && rm -f -- " + " ".join(names) + f" && rmdir counterfoil 2>/dev/null; cd / && rmdir {quoted}")
