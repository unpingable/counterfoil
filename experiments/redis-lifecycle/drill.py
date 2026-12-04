"""Five-minute Redis retirement walkthrough against a disposable server."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import redis

from counterfoil.core import Ledger
from counterfoil.discovery import inventory_binding
from counterfoil.impact import impact, render_text
from counterfoil.retirement import render_retirement, retirement
from counterfoil.service import binding, observe


def main():
    url = "redis://127.0.0.1:16379"
    old = "redis://reader:fixture-old@127.0.0.1:16379"
    with TemporaryDirectory() as directory, redis.Redis.from_url(url) as admin:
        admin.execute_command("SET", "marker", "fixture-value")
        admin.execute_command("ACL", "SETUSER", "reader", "reset", "on", ">fixture-old", "~marker", "+get")
        instance = admin.info("server")["run_id"]
        item = {"grant": "demo-redis", "generation": "C0", "operation": "read", "scope": "fixture",
                "subject": "reader", "intended": "retired", "paths": [["old-get"]],
                "coverage": {"complete": True, "envelope": "old Redis password and exact GET probe"},
                "gates": {"old-get": {"instance": instance, "sources": ["probe"], "max_age": 40,
                                      "target": {"user": "reader", "key": "marker"}}},
                "inventory": {"kind": "redis", "source": "inventory", "instance": instance,
                              "role": "reader", "max_age": 40}}
        config = {"sources": {}}
        for name, mode, kind, request, backend in (
            ("probe", "probe", "redis-get", binding(item, "old-get"), {"url": old, "identity_url": url}),
            ("inventory", "inventory", "redis-inventory", inventory_binding(item), {"url": url}),
        ):
            path = Path(directory) / (name + ".json")
            path.write_text(json.dumps({"source": name, "mode": mode, "kind": kind,
                                        "allow": [request], "backend": backend}))
            config["sources"][name] = {"argv": [sys.executable, "-m", "counterfoil.worker", str(path)],
                                       "probe": mode == "probe"}
        with Ledger(Path(directory) / "state") as db:
            revision = db.register(item)
            with redis.Redis.from_url(old, single_connection_client=True) as retained:
                assert retained.get("marker") == b"fixture-value"
                observe(db, revision, item, config, probes=True)
                initial = retirement(db, "demo-redis", "C0", start=True)
                assert initial["baseline"]["records"][0]["effective"] == "exercisable"

                admin.execute_command("ACL", "SETUSER", "reader", ">fixture-new", "<fixture-old")
                assert retained.get("marker") == b"fixture-value"
                observe(db, revision, item, config, probes=True)
                current = impact(db, "demo-redis", "C0")
                assert current["roots"][0]["effective"] == "closed", current
                assert len(current["roots"][0]["inventory"]["sessions"]) == 1, current
                assert current["retirement"] == "unestablished", current
                retirement(db, "demo-redis", "C0", update=True)
                print(render_text(current), end="")

            observe(db, revision, item, config, probes=True)
            final = retirement(db, "demo-redis", "C0", update=True)
            assert final["current"]["state"] == "sampled-closure-in-declared-scope", final
            print(render_retirement(final), end="")
            assert len(db.retirement_events()) == 3


if __name__ == "__main__":
    main()
