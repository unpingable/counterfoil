"""Native PostgreSQL enforcement and correction recovery on a disposable server."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import select
import socket
from socketserver import BaseRequestHandler, ThreadingTCPServer
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time

import psycopg
from psycopg.types.json import Jsonb

from counterfoil.core import Ledger, joint_binding
from counterfoil.service import binding, dispatch, observe, plan, status, verify
from counterfoil.worker import PG_INSTANCE, handle

ROOT = Path(__file__).resolve().parents[2]
PORT = 15439


def dsn(role, port=PORT):
    return f"host=127.0.0.1 port={port} dbname=postgres user={role}"


class Relay(BaseRequestHandler):
    def handle(self):
        with socket.create_connection(("127.0.0.1", PORT)) as backend:
            sockets = {self.request: backend, backend: self.request}
            while not self.server.cut.is_set():
                readable, _, _ = select.select(list(sockets), [], [], 0.1)
                for stream in readable:
                    data = stream.recv(65536)
                    if not data:
                        return
                    sockets[stream].sendall(data)


class Link(ThreadingTCPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Relay)
        self.cut = Event()
        self.port = self.server_address[1]
        Thread(target=self.serve_forever, daemon=True).start()

    def __exit__(self, *args):
        self.shutdown()
        super().__exit__(*args)


def execute(conn, query, parameters=()):
    return conn.execute(query, parameters).fetchone()[0]


def source(folder, name, mode, kind, request, user, port=PORT):
    path = folder / (name + ".json")
    path.write_text(json.dumps({"source": name, "mode": mode, "kind": kind,
                                "allow": [request], "backend": {"dsn": dsn(user, port)}}))
    return [sys.executable, "-m", "counterfoil.worker", str(path)]


def native_joint(admin, folder, instance):
    item = {"grant": "joint", "generation": "C0", "operation": "read", "scope": "fixture",
            "subject": "app", "intended": "active", "paths": [["a"], ["b"]],
            "coverage": {"complete": True, "envelope": "one PostgreSQL policy row"},
            "gates": {gate: {"instance": instance, "sources": ["unused"], "max_age": 30}
                      for gate in ("a", "b")},
            "joint_source": {"instance": instance, "source": "joint", "max_age": 30}}
    request = joint_binding(item)
    command = source(folder, "joint", "joint", "pg-joint", request, "observe_role")
    cfg = {"sources": {"joint": {"argv": command}}}
    with Ledger(folder / "joint-ledger") as db, psycopg.connect(dsn("app_role"), autocommit=True) as app:
        revision = db.register(item)
        admin.execute("INSERT INTO counterfoil_joint.policy VALUES (%s,'app_role','observe_role',%s,'marker')",
                      (Jsonb(request), Jsonb({"a": False, "b": True})))
        assert execute(app, "SELECT counterfoil_joint.exercise(%s,0)", (Jsonb(request),)) is None
        assert execute(app, "SELECT counterfoil_joint.exercise(%s,1)", (Jsonb(request),)) == "marker"
        observe(db, revision, item, cfg)
        assert status(db, revision, item)["effective"] == "exercisable"
        with psycopg.connect(dsn("postgres")) as writer, ThreadPoolExecutor(max_workers=1) as pool:
            writer.execute("UPDATE counterfoil_joint.policy SET states=%s WHERE binding=%s",
                           (Jsonb({"a": False, "b": False}), Jsonb(request)))
            setting = {"dsn": dsn("observe_role")}
            contract = {"source": "joint", "kind": "pg-joint", "mode": "joint", "allow": [request],
                        "backend": setting}
            capture = pool.submit(handle, contract, {"mode": "joint", "binding": request})
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                if execute(admin, """SELECT EXISTS(SELECT 1 FROM pg_stat_activity
                        WHERE usename='observe_role' AND wait_event_type='Lock')"""):
                    break
                time.sleep(.05)
            else:
                raise AssertionError("observer did not wait for the policy transition")
            writer.commit()
            assert capture.result()["states"] == {"a": False, "b": False}
        assert all(execute(app, "SELECT counterfoil_joint.exercise(%s,%s)", (Jsonb(request), p)) is None
                   for p in (0, 1))
        observe(db, revision, item, cfg)
        result = status(db, revision, item)
        assert (result["effective"], result["basis"]) == ("closed", "joint-observation")
    print("native policy: open route, blocked concurrent capture, then closed alternatives", flush=True)


def correction(admin, folder, instance):
    with Link() as observer, Link() as corrector, psycopg.connect(dsn("app_role"), autocommit=True) as app:
        pid, started = admin.execute("SELECT pid,backend_start FROM pg_stat_activity WHERE pid=%s",
                                     (app.info.backend_pid,)).fetchone()
        target = {"pid": pid, "backend_start": started.isoformat(), "role": "app_role",
                  "database": "postgres", "epoch": "fixture-1"}
        item = {"grant": "correction", "generation": "C0", "operation": "read", "scope": "fixture",
                "subject": "app", "intended": "retired", "paths": [["session"]],
                "coverage": {"complete": True, "envelope": "one exact native session"},
                "gates": {"session": {"instance": instance, "sources": ["observe"], "target": target,
                                      "max_age": 30, "correction": "terminate-session"}}}
        request = binding(item, "session")
        admin.execute("""INSERT INTO authority_reconcile.intent
            VALUES ('fixture','correction','C0','read',%s,'app_role','postgres',%s,%s,true)""",
                      (target["epoch"], pid, started))
        inspect = source(folder, "observe", "observe", "pg-session", request, "observe_role", observer.port)
        fix = source(folder, "correct", "correct", "pg-session", request, "correct_role", corrector.port)
        admission = folder / "external-admission"
        admission.write_text('{"admitted":true}')
        cfg = {"sources": {"observe": {"argv": inspect}},
               "correction": {"source": "correct", "argv": fix, "admission_file": str(admission),
                              "allow": [{"kind": "terminate-session", "binding": request}]}}
        with Ledger(folder / "state") as db:
            revision = db.register(item)
            observe(db, revision, item, cfg)
            action = plan(db, revision, item, "session")
            observer.cut.set()
            assert dispatch(db, cfg, action) == "cancelled"
            assert execute(admin, "SELECT count(*) FROM authority_reconcile.requests") == 0
            observer.cut.clear()
            observe(db, revision, item, cfg)
            action = plan(db, revision, item, "session")
            corrector.cut.set()
            assert dispatch(db, cfg, action) == "unresolved"
            assert execute(admin, "SELECT count(*) FROM authority_reconcile.requests") == 0
            assert execute(app, "SELECT 1") == 1
            corrector.cut.clear()
            # An uncertain action remains verification-only even after transport returns.
            try:
                dispatch(db, cfg, action)
            except ValueError as error:
                assert str(error) == "action already dispatched or resolved"
            else:
                raise AssertionError("uncertain request was replayed")
        print("independent observer and corrective relay cuts suppressed native dispatch/replay", flush=True)

        # Use a separate orchestrator ledger for the lost-reply control.
        before = folder / "before"
        survivor = folder / "external-receipt"
        swallow = """import subprocess,sys,json
reply=subprocess.check_output(sys.argv[1:],input=sys.stdin.buffer.read())
assert json.loads(reply)['status']=='accepted'
sys.exit(73)
"""
        cfg["correction"]["argv"] = [sys.executable, "-c", swallow, *fix]
        with Ledger(folder / "lost") as db, Ledger(before) as backup:
            revision = db.register(item)
            observe(db, revision, item, cfg)
            action = plan(db, revision, item, "session")
            db.connection.backup(backup.connection)
            assert dispatch(db, cfg, action) == "unresolved"
            assert execute(admin, "SELECT count(*) FROM authority_reconcile.requests WHERE request_id=%s",
                           (action,)) == 1
            survivor.write_text(action)
            observer.cut.set()
            assert verify(db, cfg, action) == "unresolved"
            observer.cut.clear()
            assert verify(db, cfg, action) == "observed-effective"
            assert db.events(action=action)[-1]["data"]["attribution"] == "unestablished"
        admission.write_text('{"admitted":false}')
        admin.execute("DELETE FROM authority_reconcile.requests WHERE request_id=%s", (action,))
        # Restore both the orchestrator and native receipt state while retaining the external hold.
        with Ledger(before) as backup, Ledger(folder / "lost") as db:
            backup.connection.backup(db.connection)
            assert survivor.read_text() == action
            assert db.events(action=action)[-1]["kind"] == "requested"
            assert execute(admin, "SELECT count(*) FROM authority_reconcile.requests") == 0
            def assert_held():
                try:
                    dispatch(db, cfg, action)
                except ValueError as error:
                    assert "correction held" in str(error)
                else:
                    raise AssertionError("missing recovery admission allowed dispatch")

            assert_held()
            assert db.events(action=action)[-1]["kind"] == "requested"
            survivor.unlink()
            admission.unlink()
            assert_held()
            assert db.events(action=action)[-1]["kind"] == "requested"
            try:
                verify(db, cfg, action)
            except ValueError as error:
                assert str(error) == "action has no dispatched effect to verify"
            else:
                raise AssertionError("a lost action history was inferred from absence")
            db.record(revision, "obligation", {"name": "unresolved prior dispatch", "state": "pending"})
            observe(db, revision, item, cfg)
            result = status(db, revision, item)
            assert result["effective"] == "closed"
            assert result["obligations"] == [{"name": "unresolved prior dispatch", "state": "pending"}]
            view = (db.events(action=action)[-1]["kind"],
                    execute(admin, "SELECT count(*) FROM authority_reconcile.requests"),
                    result["effective"])
        print("native lost reply verified; external receipt survived rollback in one view;"
              " removing it left attribution unresolved and kept dispatch held", flush=True)
        return view


def natural_exit(admin, folder, instance):
    with Ledger(folder / "natural") as db:
        with psycopg.connect(dsn("app_role"), autocommit=True) as app:
            pid, started = admin.execute("SELECT pid,backend_start FROM pg_stat_activity WHERE pid=%s",
                                         (app.info.backend_pid,)).fetchone()
            target = {"pid": pid, "backend_start": started.isoformat(), "role": "app_role",
                      "database": "postgres", "epoch": "natural-1"}
            item = {"grant": "natural", "generation": "C0", "operation": "read", "scope": "fixture",
                    "subject": "app", "intended": "retired", "paths": [["session"]],
                    "coverage": {"complete": True, "envelope": "one exact native session"},
                    "gates": {"session": {"instance": instance, "sources": ["natural"],
                                          "target": target, "max_age": 30, "correction": "terminate-session"}}}
            request = binding(item, "session")
            inspect = source(folder, "natural", "observe", "pg-session", request, "observe_role")
            config = {"sources": {"natural": {"argv": inspect}}}
            revision = db.register(item)
            observe(db, revision, item, config)
            action = plan(db, revision, item, "session")
        observe(db, revision, item, config)
        return (db.events(action=action)[-1]["kind"],
                execute(admin, "SELECT count(*) FROM authority_reconcile.requests"),
                status(db, revision, item)["effective"])


def main():
    with TemporaryDirectory(prefix="counterfoil-postgresql-") as path, psycopg.connect(
        dsn("postgres"), autocommit=True
    ) as admin:
        for sql in ("deploy/postgresql.sql", "deploy/postgresql-joint.sql"):
            admin.execute((ROOT / sql).read_text())
        admin.execute("""
            CREATE ROLE app_role LOGIN;
            CREATE ROLE observe_role LOGIN;
            CREATE ROLE correct_role LOGIN;
            GRANT pg_read_all_stats TO observe_role;
            GRANT EXECUTE ON FUNCTION pg_control_system() TO observe_role,correct_role;
            GRANT USAGE ON SCHEMA counterfoil_joint TO observe_role,app_role;
            GRANT EXECUTE ON FUNCTION counterfoil_joint.exercise(jsonb,integer) TO app_role;
            GRANT EXECUTE ON FUNCTION counterfoil_joint.capture(jsonb) TO observe_role;
            GRANT USAGE ON SCHEMA authority_reconcile TO correct_role;
            GRANT EXECUTE ON FUNCTION authority_reconcile.terminate(text,text,text,text,text,text,integer,
                timestamptz,name,name,uuid) TO correct_role;
        """)
        instance = execute(admin, PG_INSTANCE)
        native_joint(admin, Path(path), instance)
        rolled_back = correction(admin, Path(path), instance)
        assert rolled_back == natural_exit(admin, Path(path), instance) == ("requested", 0, "closed")
        print("normalized native views coincide after correction plus rollback and natural exit", flush=True)


if __name__ == "__main__":
    main()
