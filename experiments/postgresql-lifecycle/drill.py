"""Observe session exposure around one disposable native password rotation."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import psycopg

from counterfoil.core import Ledger
from counterfoil.discovery import PG_INSTANCE, inventory_binding
from counterfoil.impact import impact, render_text
from counterfoil.service import binding, observe


ADMIN = "host=127.0.0.1 port=15439 dbname=postgres user=postgres"


def main():
    with TemporaryDirectory() as directory, psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute("CREATE ROLE lifecycle_app LOGIN PASSWORD 'fixture-old'")
        admin.execute("CREATE ROLE lifecycle_observer LOGIN")
        admin.execute("CREATE ROLE lifecycle_member")
        admin.execute("GRANT lifecycle_app TO lifecycle_member")
        admin.execute("CREATE ROLE lifecycle_indirect")
        admin.execute("GRANT lifecycle_member TO lifecycle_indirect")
        admin.execute("CREATE TABLE lifecycle_owned (id integer)")
        admin.execute("ALTER TABLE lifecycle_owned OWNER TO lifecycle_app")
        admin.execute("GRANT pg_read_all_stats TO lifecycle_observer")
        admin.execute("GRANT EXECUTE ON FUNCTION pg_control_system() TO lifecycle_observer")
        hba = Path(admin.execute("SHOW hba_file").fetchone()[0])
        hba.write_text("host postgres lifecycle_app 127.0.0.1/32 scram-sha-256\n" + hba.read_text())
        admin.execute("SELECT pg_reload_conf()")
        instance = admin.execute(PG_INSTANCE).fetchone()[0]
        endpoint = ADMIN.rsplit(" ", 1)[0]
        old = endpoint + " user=lifecycle_app password=fixture-old"
        inspector = endpoint + " user=lifecycle_observer"
        item = {"grant": "demo", "generation": "C0", "operation": "login", "scope": "fixture", "subject": "app",
                "intended": "retired", "paths": [["old-login"]],
                "coverage": {"complete": True, "envelope": "exact old password login"},
                "gates": {"old-login": {"instance": instance, "sources": ["probe"], "max_age": 40,
                                        "target": {"role": "lifecycle_app"}}},
                "inventory": {"source": "inventory", "instance": instance, "role": "lifecycle_app",
                              "database": "postgres", "max_age": 40}}
        config = {"sources": {}}
        for name, mode, kind, request, backend in (
            ("probe", "probe", "pg-login", binding(item, "old-login"), {"dsn": old, "instance_dsn": inspector}),
            ("inventory", "inventory", "pg-inventory", inventory_binding(item), {"dsn": inspector}),
        ):
            path = Path(directory) / (name + ".json")
            path.write_text(json.dumps({"source": name, "mode": mode, "kind": kind,
                                        "allow": [request], "backend": backend}))
            config["sources"][name] = {"argv": [sys.executable, "-m", "counterfoil.worker", str(path)],
                                       "probe": mode == "probe"}
        with Ledger(Path(directory) / "state") as db:
            revision = db.register(item)
            with psycopg.connect(old, autocommit=True) as retained:
                observe(db, revision, item, config, probes=True)
                pre = impact(db, "demo", "C0")
                assert pre["roots"][0]["effective"] == "exercisable", pre
                assert pre["roots"][0]["inventory"]["members"] == ["lifecycle_member"], pre
                assert any(r["role"] == "lifecycle_indirect" and r["inherits"]
                           for r in pre["roots"][0]["inventory"]["role_access"]), pre
                assert any(o["kind"] == "owner" and "lifecycle_owned" in o["object"]
                           for o in pre["roots"][0]["inventory"]["objects"]), pre
                admin.execute("ALTER ROLE lifecycle_app PASSWORD 'fixture-new'")
                rotated = datetime.now(timezone.utc).isoformat()
                db.record(revision, "rotation-metadata", {"source": "fixture-admin", "recorded": True,
                                                         "event_time": rotated})
                observe(db, revision, item, config, probes=True)
                post = impact(db, "demo", "C0")
                assert post["roots"][0]["effective"] == "closed", post
                assert post["retirement"] == "unestablished", post
                assert retained.execute("SELECT 1").fetchone()[0] == 1
                assert [s["relative_to_rotation"] for s in post["roots"][0]["inventory"]["sessions"]] == [
                    "predates-rotation"], post
                print(render_text(post), flush=True)
            admin.execute("REVOKE lifecycle_app FROM lifecycle_member")
            admin.execute("ALTER TABLE lifecycle_owned OWNER TO postgres")
            observe(db, revision, item, config, probes=True)
            final = impact(db, "demo", "C0")
            assert final["retirement"] == "sampled-closure-in-declared-scope", final
            print(render_text(final), flush=True)


if __name__ == "__main__":
    main()
