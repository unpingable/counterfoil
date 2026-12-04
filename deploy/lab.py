"""Operational acceptance driver. Run only in the disposable lab container."""

from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import redis

sys.path.insert(0, "/src/experiments/postgres-session-retirement")
from experiment import daemon, reserve_port, vault_request, wait_for
from counterfoil.worker import PG_INSTANCE, PG_PRESENT
from counterfoil.core import KEY_FIELDS
from counterfoil.service import binding

PG, VAULT, REDIS, OBS, PROBE, FIX, ISSUER, CLIENT = range(21001, 21009)
LAB_PYTHON = sys.executable
ROOT = Path(__file__).resolve().parents[1]
FIX_FUNCTION = "authority_reconcile.terminate(text,text,text,text,text,text,integer,timestamptz,name,name,uuid)"
KEY = dict(grant="fixture-reader", generation="C0", operation="read-marker", scope="lab")
ACTIVE = ("fixture-reader", "C0", "read-marker", "lab")


def secret():
    return secrets.token_hex(24)


def as_uid(uid):
    return ["setpriv", f"--reuid={uid}", f"--regid={uid}", "--clear-groups", "--no-new-privs"]


def private(path, data, uid=0, mode=0o600):
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(data)
            os.fchmod(handle.fileno(), mode)
            os.fchown(handle.fileno(), uid, uid)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return path


def put(path, data, uid=0):
    return private(path, json.dumps(data), uid)


def run(command, body=None, *, check=True):
    result = subprocess.run(command, input=body, capture_output=True, text=True, timeout=35)
    if check and result.returncode:
        # This lab has synthetic credentials but still omits subprocess output
        # and arguments from its failure records.
        raise RuntimeError(f"child failed ({result.returncode}) [{result.stderr.split(':', 1)[0][:100]}]")
    return result


class Lab:
    def __init__(self, directory, stack):
        self.root = directory
        self.stack = stack
        self.prefix = [LAB_PYTHON, "-m", "counterfoil.cli"]
        self.ledger = directory / "ledger.db"
        directory.chmod(0o711)

    def child(self, uid, argv, env=None):
        proc = self.stack.enter_context(daemon(as_uid(uid) + argv, self.root, env))
        real_uid = int(next(line for line in Path(f"/proc/{proc.pid}/status").read_text().splitlines()
                            if line.startswith("Uid:")).split()[1])
        if real_uid != uid:
            wait_for(lambda: f"\t{uid}\t" in Path(f"/proc/{proc.pid}/status").read_text(),
                     "child uid", proc)
        return proc

    def start_postgres(self):
        self.admin_password = secret()
        self.pgport = reserve_port()
        path = self.root / "pg"
        path.mkdir(mode=0o700)
        os.chown(path, PG, PG)
        password_file = private(path / "pw", self.admin_password + "\n", PG)
        pg_bin = Path("/usr/lib/postgresql/16/bin")
        run(as_uid(PG) + [str(pg_bin / "initdb"), "-D", str(path / "data"), "-U", "postgres",
                          "-A", "scram-sha-256", "--locale=C", "-E", "UTF8", "--pwfile", str(password_file)])
        password_file.unlink()
        proc = self.child(PG, [str(pg_bin / "postgres"), "-D", str(path / "data"), "-h", "127.0.0.1",
                               "-k", str(path), "-p", str(self.pgport)])
        self.admin_dsn = self.dsn("postgres", self.admin_password)
        wait_for(lambda: self.pg_ready(), "postgres", proc)
        self.admin = self.stack.enter_context(psycopg.connect(self.admin_dsn, autocommit=True))
        self.pg_instance = self.admin.execute(PG_INSTANCE).fetchone()[0]
        self.admin.execute((ROOT / "deploy/postgresql.sql").read_text())
        self.observer_password, self.correction_password, self.identity_password = secret(), secret(), secret()
        for name, password in (("specimen", secret()), ("observer", self.observer_password),
                               ("corrector", self.correction_password), ("instance_reader", self.identity_password)):
            self.admin.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(name), sql.Literal(password)
            ))
        self.admin.execute("GRANT pg_read_all_stats TO observer")
        self.admin.execute("GRANT EXECUTE ON FUNCTION pg_control_system() TO observer, corrector, instance_reader")
        self.admin.execute("GRANT USAGE ON SCHEMA authority_reconcile TO corrector")
        self.admin.execute(f"GRANT EXECUTE ON FUNCTION {FIX_FUNCTION} TO corrector")
        self.admin.execute("CREATE TABLE public.marker(value integer NOT NULL)")
        self.admin.execute("INSERT INTO public.marker VALUES (42)")
        self.admin.execute("GRANT SELECT ON public.marker TO specimen")
        return proc.pid

    def pg_ready(self):
        try:
            with psycopg.connect(self.admin_dsn, connect_timeout=2):
                return True
        except psycopg.OperationalError:
            return False

    def dsn(self, user, password):
        return make_conninfo(host="127.0.0.1", port=self.pgport, dbname="postgres", user=user,
                             password=password, sslmode="disable")

    def start_vault(self):
        self.vport = reserve_port()
        self.vtoken = secret()
        path = self.root / "vault"
        path.mkdir(mode=0o711)
        os.chown(path, VAULT, VAULT)
        self.audit_path = path / "audit.log"
        self.health = f"http://127.0.0.1:{self.vport}/v1/sys/health"
        proc = self.child(VAULT, ["/tool/vault", "server", "-dev", "-dev-no-store-token",
                                  "-dev-listen-address", f"127.0.0.1:{self.vport}"],
                          dict(os.environ, VAULT_DEV_ROOT_TOKEN_ID=self.vtoken))
        wait_for(self.vault_ready, "vault", proc)
        self.cluster = self.vault("sys/health")["cluster_id"]
        self.vault("sys/audit/fixture", {"type": "file", "options": {
            "file_path": str(self.audit_path), "mode": "0644"
        }})
        self.vault("sys/mounts/database", {"type": "database"})
        self.vault("database/config/lab", {
            "plugin_name": "postgresql-database-plugin",
            "connection_url": "postgresql://{{username}}:{{password}}@127.0.0.1:"
                              + str(self.pgport) + "/postgres?sslmode=disable",
            "username": "postgres", "password": self.admin_password, "allowed_roles": "specimen",
        })
        self.vault("database/static-roles/specimen", {
            "db_name": "lab", "username": "specimen", "rotation_period": "24h",
            "rotation_statements": ['ALTER ROLE "{{name}}" PASSWORD \'{{password}}\''],
        })
        return proc.pid

    def vault(self, path, body=None):
        return vault_request(self.vport, self.vtoken, path, body)

    def vault_ready(self):
        try:
            return self.vault("auth/token/lookup-self")["data"]["id"] == self.vtoken
        except OSError:
            return False

    def start_redis(self):
        self.redis_port = reserve_port()
        self.redis_password = secret()
        conf = private(self.root / "redis.conf",
                       f"bind 127.0.0.1\nport {self.redis_port}\n"
                       f"save \"\"\nappendonly no\nrequirepass {self.redis_password}\n", REDIS)
        proc = self.child(REDIS, ["redis-server", str(conf)])
        self.radmin = self.stack.enter_context(redis.Redis(host="127.0.0.1", port=self.redis_port,
                                                            password=self.redis_password, socket_timeout=2))
        wait_for(self.redis_ready, "redis", proc)
        self.redis_instance = self.radmin.info("server")["run_id"]
        self.radmin.set("marker", 42)
        self.redis_user, self.redis_observer = secret(), secret()
        self.radmin.execute_command("ACL", "SETUSER", "reader", "reset", "on", ">" + self.redis_user,
                                    "~marker", "+get")
        self.radmin.execute_command("ACL", "SETUSER", "observer", "reset", "on", ">" + self.redis_observer,
                                    "+info", "+acl|dryrun")
        return proc.pid

    def redis_ready(self):
        try:
            return self.radmin.ping()
        except redis.ConnectionError:
            return False

    def worker(self, name, uid, mode, kind, backend, allow):
        conf = put(self.root / (name + ".json"), {
            "mode": mode, "kind": kind, "source": name, "backend": backend, "allow": allow,
        }, uid)
        return as_uid(uid) + [LAB_PYTHON, "-m", "counterfoil.worker", str(conf)]

    def cli(self, config, command, *args, check=True, db=None):
        argv = self.prefix + ["--db", str(db or self.ledger)]
        if config is not None:
            argv += ["--config", str(config)]
        result = run(argv + [command, *map(str, args)], check=check)
        return result if not check else json.loads(result.stdout)

    def declare(self, declaration, db=None):
        path = put(self.root / "declaration.json", declaration)
        return self.cli(None, "register", path, db=db)["revision"]

    def status(self, config, *, probes=False, db=None):
        return self.cli(config, "observe", *ACTIVE, *(["--probe"] if probes else []), db=db)

    def pg_accepts(self, password):
        try:
            with psycopg.connect(self.dsn("specimen", password), connect_timeout=2) as connection:
                return connection.execute("SELECT value FROM public.marker").fetchone()[0] == 42
        except psycopg.OperationalError as error:
            if 'password authentication failed for user "specimen"' in str(error):
                return False
            raise

    def redis_effect(self):
        with redis.Redis(host="127.0.0.1", port=self.redis_port,
                         username="reader", password=self.redis_user) as client:
            return client.get("marker") == b"42"

    def set_epoch(self, epoch):
        with self.admin.transaction():
            self.admin.execute("SELECT pg_advisory_xact_lock(1788905194, 1)")
            self.admin.execute("UPDATE authority_reconcile.intent SET epoch=%s", (epoch,))

    def configure(self):
        self.c0 = self.vault("database/static-creds/specimen")["data"]["password"]
        self.old_verifier = self.admin.execute(
            "SELECT rolpassword FROM pg_authid WHERE rolname='specimen'"
        ).fetchone()[0]
        self.tracked = self.stack.enter_context(psycopg.connect(self.dsn("specimen", self.c0), autocommit=True))
        self.auto_tracked = self.stack.enter_context(
            psycopg.connect(self.dsn("specimen", self.c0), autocommit=True)
        )
        pid, started = self.tracked.execute("""
            SELECT pid, backend_start FROM pg_stat_activity WHERE pid=pg_backend_pid()
        """).fetchone()
        self.target = dict(pid=pid, backend_start=started.isoformat(), role="specimen", database="postgres", epoch="e1")
        self.admin.execute("""
            INSERT INTO authority_reconcile.intent
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,true)
        """, (KEY["scope"], KEY["grant"], KEY["generation"], KEY["operation"], "e1",
              "specimen", "postgres", pid, started))
        self.issuer = self.root / "issuer-current.json"
        self.write_issuer(True)
        self.spec = dict(
            KEY, subject="specimen", intended="active",
            dependencies=[{"relation": "depends-on", "grant": "lab-login"}],
            paths=[["session"], ["redis", "redis-sample"]],
            coverage={"complete": True, "envelope": "fixture read route definitions and tracked connection"},
            gates={
                "session": dict(instance=self.pg_instance, sources=["pg-observer"], max_age=15,
                                target=self.target, correction="terminate-session"),
                "login": dict(instance=self.pg_instance, sources=["pg-probe"], max_age=15,
                              target={"role": "specimen"}),
                "redis": dict(instance=self.redis_instance, sources=["redis-observer"], max_age=15,
                              target={"user": "reader", "key": "marker"}),
                "redis-sample": dict(instance=self.redis_instance, sources=["redis-probe"], max_age=15,
                                     target={"user": "reader", "key": "marker"}),
                "issuer": dict(instance="lab-external-issuer", sources=["issuer"], max_age=15),
            }, issuer_gate="issuer", rotation_sources=["vault-audit"],
        )
        observe_dsn = self.dsn("observer", self.observer_password)
        redis_identity = f"redis://observer:{self.redis_observer}@127.0.0.1:{self.redis_port}"
        settings = {
            "pg-observer": {"argv": self.worker("pg-observer", OBS, "observe", "pg-session", {"dsn": observe_dsn},
                                              [binding(self.spec, "session")])},
            "pg-probe": {"argv": self.worker("pg-probe", PROBE, "probe", "pg-login",
                                           {"dsn": self.dsn("specimen", self.c0), "instance_dsn": self.dsn("instance_reader", self.identity_password)},
                                           [binding(self.spec, "login")]), "probe": True},
            "redis-observer": {"argv": self.worker("redis-observer", OBS, "observe", "redis-acl",
                                                 {"url": redis_identity}, [binding(self.spec, "redis")])},
            "redis-probe": {"argv": self.worker(
                "redis-probe", PROBE, "probe", "redis-get", {
                    "url": f"redis://reader:{self.redis_user}@127.0.0.1:{self.redis_port}",
                    "identity_url": redis_identity,
                }, [binding(self.spec, "redis-sample")],
            ), "probe": True},
            "issuer": {"argv": self.worker("issuer", ISSUER, "observe", "file-issuer", {"file": str(self.issuer)},
                                          [binding(self.spec, "issuer")])},
            "vault-audit": {"argv": self.worker("vault-audit", OBS, "rotation", "vault-audit",
                                              {"health_url": self.health, "audit_file": str(self.audit_path)},
                                              [{"key": KEY, "instance": self.cluster,
                                                "path": "database/rotate-role/specimen"}])},
        }
        terminate_binding = binding(self.spec, "session")
        self.correction = dict(
            source="pg-corrector",
            argv=self.worker("pg-corrector", FIX, "correct", "pg-session",
                             {"dsn": self.dsn("corrector", self.correction_password)}, [terminate_binding]),
            allow=[{"kind": "terminate-session", "binding": terminate_binding}],
        )
        self.full = put(self.root / "full.json", {"sources": settings, "correction": self.correction})
        self.readonly = put(self.root / "observe.json", {"sources": settings})
        self.partial = put(self.root / "partial.json",
                           {"sources": {k: v for k, v in settings.items() if k not in {"redis-observer", "redis-probe", "issuer"}}})
        self.settings = settings

    def write_issuer(self, valid):
        put(self.issuer, {"key": KEY, "instance": "lab-external-issuer", "current": valid,
                          "valid_until": time.time() + 600}, ISSUER)

    def release_marker(self, topology):
        # The consumer emits the marker only through the specified operation
        # entry point. Decisions come from native requests, not the ledger.
        if topology == "either":
            return 42 if self.retained_effect() or self.redis_effect() else None
        if topology == "both":
            return 42 if self.retained_effect() and self.redis_effect() else None
        raise ValueError("unknown read topology")

    def retained_effect(self):
        try:
            return self.tracked.execute("SELECT value FROM public.marker").fetchone()[0] == 42
        except psycopg.OperationalError:
            if self.tracked.broken:
                return False
            raise

    def snapshot(self, destination):
        with closing(sqlite3.connect(self.ledger)) as original, closing(sqlite3.connect(destination)) as clone:
            original.backup(clone)

    def restore_verifier(self, verifier):
        self.admin.execute(sql.SQL("ALTER ROLE specimen PASSWORD {}").format(sql.Literal(verifier)))

    def login_view(self, old_ledger, name, prior_spec):
        database = self.root / (name + ".db")
        shutil.copyfile(old_ledger, database)
        self.declare(dict(prior_spec, paths=[["login"]]), database)
        sources = {"pg-probe": self.settings["pg-probe"]}
        restricted = put(self.root / "login-only.json", {"sources": sources})
        with_witness = put(self.root / "login-and-issuer.json", {"sources": {
            **sources, "issuer": self.settings["issuer"],
        }})
        return (self.status(restricted, probes=True, db=database),
                self.status(with_witness, probes=True, db=database))

    def restoration(self, old_ledger, prior_spec, twin, valid):
        c1_verifier = self.admin.execute("SELECT rolpassword FROM pg_authid WHERE rolname='specimen'").fetchone()[0]
        new_consumer = self.c1
        current_consumer = put(self.root / "running-consumer.json", {"password": new_consumer}, CLIENT)
        saved_consumer = put(self.root / "prior-consumer.json", {"password": self.c0}, CLIENT)

        def read_credentials():
            return json.loads(current_consumer.read_text())["password"]

        def restore_consumer():
            shutil.copyfile(saved_consumer, current_consumer)

        restore_consumer()
        consumer = {"consumer_effect": self.pg_accepts(read_credentials()), "c0_effect": self.pg_accepts(self.c0)}
        put(current_consumer, {"password": new_consumer}, CLIENT)
        self.restore_verifier(self.old_verifier)
        enforcer = {"consumer_effect": self.pg_accepts(read_credentials()), "c0_effect": self.pg_accepts(self.c0)}
        restore_consumer()

        revoked, invalid = self.login_view(old_ledger, "revoked", prior_spec)
        fields = ("gates", "paths", "effective", "legitimacy", "declared_intent")
        equal = all(revoked[field] == twin[field] for field in fields)
        result = {"consumer_only": consumer, "enforcer_only": enforcer,
                  "shared_consumer_effect": self.pg_accepts(read_credentials()),
                  "equal_restricted_assessment": equal, "restricted_legitimacy": revoked["legitimacy"],
                  "shared_effective": invalid["effective"], "revoked_legitimacy": invalid["legitimacy"],
                  "current_twin_legitimacy": valid["legitimacy"]}
        assert invalid["attention"] == "divergence"
        self.restore_verifier(c1_verifier)
        assert result == {"consumer_only": {"consumer_effect": False, "c0_effect": False},
                          "enforcer_only": {"consumer_effect": False, "c0_effect": True},
                          "shared_consumer_effect": True, "equal_restricted_assessment": True,
                          "restricted_legitimacy": "unresolved", "shared_effective": "exercisable",
                          "revoked_legitimacy": "invalid", "current_twin_legitimacy": "current"}, result
        return result

    def rotate(self):
        self.vault("database/rotate-role/specimen", {})
        self.c1 = self.vault("database/static-creds/specimen")["data"]["password"]
        self.write_issuer(False)
        assert not self.pg_accepts(self.c0) and self.pg_accepts(self.c1) and self.retained_effect()

    def guard_denies_observer(self):
        dsn = self.dsn("observer", self.observer_password)
        args = (KEY["scope"], KEY["grant"], KEY["generation"], KEY["operation"], "e1",
                self.pg_instance, self.target["pid"], self.target["backend_start"], "specimen", "postgres",
                "ce3f2e84-c3f0-4f7c-aa2d-6c1674bd27ee")
        try:
            with psycopg.connect(dsn, autocommit=True) as connection:
                connection.execute(f"SELECT {FIX_FUNCTION.split('(')[0]}(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", args)
        except psycopg.errors.InsufficientPrivilege:
            return True
        return False

    def machine_correction(self):
        pid, started = self.auto_tracked.execute("""
            SELECT pid, backend_start FROM pg_stat_activity WHERE pid=pg_backend_pid()
        """).fetchone()
        target = dict(self.target, pid=pid, backend_start=started.isoformat(), epoch="machine-1")
        declared = dict(
            self.spec, scope="lab-machine", paths=[["session"]], issuer_gate=None, rotation_sources=[],
            gates={"session": dict(self.spec["gates"]["session"], target=target)},
        )
        self.admin.execute("""
            INSERT INTO authority_reconcile.intent
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,true)
        """, (declared["scope"], KEY["grant"], KEY["generation"], KEY["operation"],
              target["epoch"], target["role"], target["database"], pid, started))
        record = binding(declared, "session")
        observe_argv = self.worker("machine-observe", OBS, "observe", "pg-session", {
            "dsn": self.dsn("observer", self.observer_password)
        }, [record])
        correction_argv = self.worker("machine-correct", FIX, "correct", "pg-session", {
            "dsn": self.dsn("corrector", self.correction_password)
        }, [record])
        declared["gates"]["session"]["sources"] = ["machine-observe"]
        config = put(self.root / "machine-orchestrator.json", {
            "sources": {"machine-observe": {"argv": observe_argv}},
            "correction": {
                "source": "machine-correct", "argv": correction_argv,
                "allow": [{"kind": "terminate-session", "binding": record}],
            },
        })
        store = self.root / "machine.db"
        self.declare(declared, store)
        result = self.cli(config, "run", "--auto", db=store)["actions"]
        assert len(result) == 1
        action = result[0]["action"]
        wait_for(lambda: self.cli(config, "verify", action, db=store)["status"] == "observed-effective",
                 "machine correction verification")
        history = self.cli(None, "action", action, db=store)
        assert [e["kind"] for e in history][:3] == ["requested", "dispatching", "accepted"]
        duplicate = self.cli(config, "run", "--auto", db=store)["actions"]
        assert duplicate == []
        assert self.admin.execute("SELECT count(*) FROM authority_reconcile.requests").fetchone()[0] == 2
        try:
            self.auto_tracked.execute("SELECT value FROM public.marker")
        except psycopg.OperationalError:
            assert self.auto_tracked.broken
        else:
            raise RuntimeError("machine-target session still exercised authority")

    def acceptance(self):
        self.configure()
        self.declare(self.spec)
        first = self.status(self.full, probes=True)
        assert first["legitimacy"] == "current" and first["effective"] == "exercisable"
        assert all(first["gates"][gate]["state"] is True for gate in ("session", "login", "redis", "redis-sample"))
        assert self.release_marker("either") == self.release_marker("both") == 42
        old_ledger = self.root / "prior-ledger.db"
        self.snapshot(old_ledger)
        prior_spec = dict(self.spec)
        twin, valid = self.login_view(old_ledger, "twin", prior_spec)
        self.cli(None, "obligation", *ACTIVE, "settle-retained-work")
        self.rotate()
        self.spec["intended"] = "retired"
        self.declare(self.spec)
        rotated = self.status(self.full, probes=True)
        assert rotated["gates"]["session"]["state"] is True
        assert rotated["gates"]["login"]["state"] is False and rotated["legitimacy"] == "invalid"
        assert any(item["state"] == "pending" for item in rotated["obligations"])
        audit = self.cli(None, "history", *ACTIVE)
        assert any(e["kind"] == "rotation-metadata" and e["data"]["recorded"] for item in audit["revisions"]
                   for e in item["events"])

        action = self.cli(None, "plan", *ACTIVE, "session")["action"]
        assert self.cli(self.readonly, "apply", action, check=False).returncode == 2
        assert self.guard_denies_observer()
        # The probe process cannot read the correction credential config.
        forbidden = run(as_uid(PROBE) + ["test", "-r", str(self.root / "pg-corrector.json")], check=False)
        assert forbidden.returncode == 1
        wrong_worker = run(self.settings["pg-observer"]["argv"], json.dumps(
            dict(binding(self.spec, "session"), mode="observe", generation="C1")
        ), check=False)
        assert wrong_worker.returncode == 2

        self.set_epoch("e2")
        assert self.cli(self.full, "apply", action)["status"] == "failed"
        assert self.retained_effect()
        self.set_epoch("e1")

        # Positive execution reaches PostgreSQL, then the transport dies before
        # the CLI can persist the receipt. Restart must verify without replay.
        action = self.cli(None, "plan", *ACTIVE, "session")["action"]
        crash_fix = dict(self.correction, argv=[
            LAB_PYTHON, str(Path(__file__).resolve()), "--interrupt-caller", *self.correction["argv"]
        ])
        crash = put(self.root / "crash.json", {"sources": self.settings, "correction": crash_fix})
        assert self.cli(crash, "apply", action, check=False).returncode == -signal.SIGKILL
        pending = self.cli(None, "action", action)
        assert pending[-1]["kind"] == "dispatching"
        assert self.cli(None, "recover")["recovered"] == [action]
        assert self.cli(None, "action", action)[-1]["kind"] == "unresolved"
        blocked_replay = self.cli(self.full, "apply", action, check=False)
        assert blocked_replay.returncode == 2
        assert self.cli(self.full, "verify", action)["status"] == "observed-effective"
        assert not self.retained_effect()
        assert self.admin.execute("SELECT count(*) FROM authority_reconcile.requests").fetchone()[0] == 1
        metrics = self.cli(None, "metrics", check=False)
        assert metrics.returncode == 0 and 'state="unresolved"} 1' in metrics.stdout
        cycle = self.cli(self.full, "run", "--auto")
        assert cycle["actions"] == [] and any(x["schema"] == "authority.assessment.v1" for x in cycle["assessments"])

        self.machine_correction()

        # The same concrete gate observations acquire different force under
        # alternative and conjunctive operation definitions.
        either = self.root / "either.db"
        both = self.root / "both.db"
        self.declare(self.spec, either)
        self.declare(dict(self.spec, paths=[["session", "redis", "redis-sample"]]), both)
        a = self.status(self.partial, db=either)
        b = self.status(self.partial, db=both)
        assert a["gates"] == b["gates"]
        assert (a["effective"], b["effective"]) == ("unresolved", "closed")
        pg_effect = self.retained_effect()
        redis_effect = self.redis_effect()
        assert redis_effect and not pg_effect
        either_read, both_read = self.release_marker("either"), self.release_marker("both")
        assert (either_read, both_read) == (42, None)
        assert self.status(self.full, db=either, probes=True)["effective"] == "unresolved"
        self.radmin.execute_command("ACL", "SETUSER", "reader", "-get")
        try:
            self.redis_effect()
        except redis.exceptions.NoPermissionError:
            redis_denied = True
        else:
            redis_denied = False
        assert redis_denied
        after_denial = self.status(self.full, db=either, probes=True)
        assert after_denial["effective"] == "unresolved"
        assert after_denial["basis"] == "joint-validity-unestablished"

        stale = self.root / "stale.db"
        stale_spec = dict(self.spec, paths=[["session"]], gates={
            "session": dict(self.spec["gates"]["session"], max_age=0.25)
        }, issuer_gate=None)
        self.declare(stale_spec, stale)
        self.status(self.full, db=stale)
        time.sleep(0.27)
        expired = self.cli(None, "show", *ACTIVE, db=stale)
        assert expired["effective"] == "unresolved"
        assert expired["gates"]["session"]["sources"]["pg-observer"] == "stale-or-future"

        mismatch = self.root / "mismatch.db"
        wrong_spec = dict(stale_spec, gates={
            "session": dict(self.spec["gates"]["session"], instance="wrong-postmaster")
        })
        wrong_settings = {"pg-observer": {"argv": self.worker(
            "pg-observer", OBS, "observe", "pg-session", {"dsn": self.dsn("observer", self.observer_password)},
            [binding(wrong_spec, "session")],
        )}}
        self.declare(wrong_spec, mismatch)
        wrong = self.status(put(self.root / "wrong-instance.json", {"sources": wrong_settings}), db=mismatch)
        assert wrong["effective"] == "unresolved" and wrong["gates"]["session"]["sources"]["pg-observer"] == "wrong-instance"

        restored = self.restoration(old_ledger, prior_spec, twin, valid)
        custody_values = (
            self.c0, self.c1, self.vtoken, self.admin_password, self.observer_password,
            self.identity_password, self.correction_password, self.redis_password, self.redis_user,
            self.redis_observer, self.old_verifier,
        )
        for file in self.root.glob("*.db*"):
            if file.suffix == ".lock":
                continue
            payload = file.read_bytes()
            assert all(token.encode() not in payload for token in custody_values), "unexpected custody material in ledger"
        return {
            "rotation": {"vault_audit": True, "old_login_accepted": False, "retained_effect": True},
            "composition": {"equal_partial_gate_evidence": True, "either": a["effective"], "both": b["effective"],
                            "either_actual_read": either_read, "both_actual_read": both_read,
                            "redis_command_denial": redis_denied},
            "authorization": {"observer_denied_by_pg": True, "observer_cli_denied": True,
                              "probe_cannot_read_correction_config": True, "changed_guard_epoch": "failed",
                              "wrong_generation_rejected": True},
            "restart": {"before_restart": "dispatching", "recovery": "unresolved",
                        "after_verification": "observed-effective", "native_requests": 1, "retained_read": False},
            "machine_correction": "accepted-and-observed-effective",
            "stale": expired["effective"], "wrong_instance": wrong["effective"], "metrics_projection": True,
            "restoration": restored, "synthetic_credentials_absent_from_ledger": True,
        }


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--interrupt-caller":
        request = sys.stdin.read()
        outcome = run(sys.argv[2:], request)
        assert json.loads(outcome.stdout)["status"] == "accepted"
        os.kill(os.getppid(), signal.SIGKILL)
        return
    if os.geteuid() != 0 or not Path("/.dockerenv").exists():
        raise RuntimeError("this driver requires root inside its disposable test container")
    with tempfile.TemporaryDirectory(prefix="authority-operational-") as tmp, ExitStack() as stack:
        lab = Lab(Path(tmp), stack)
        services = {name: {"pid": start(), "uid": uid} for name, start, uid in (
            ("postgresql", lab.start_postgres, PG), ("vault", lab.start_vault, VAULT), ("redis", lab.start_redis, REDIS)
        )}
        results = lab.acceptance()
        regressions = {}
        recipes = {
            "postgres-session-retirement": [
                str(ROOT / "experiments/postgres-session-retirement/experiment.py"),
                "--pg-bin", "/usr/lib/postgresql/16/bin", "--vault", "/tool/vault",
            ],
            "composition": [str(ROOT / "experiments/authority-composition/composition.py")],
            "restoration": [str(ROOT / "experiments/authority-composition/restoration.py")],
        }
        for name, argv in recipes.items():
            regression = json.loads(run(as_uid(OBS) + [LAB_PYTHON] + argv).stdout)
            regressions[name] = regression.get("semantic_result", regression.get("supported"))
        report = {
            "schema": "authority.lab-result.v1", "result": "passed",
            "services": services, "worker_uids": {"observer": OBS, "probe": PROBE, "correction": FIX, "issuer": ISSUER},
            "python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version,
            "postgresql": lab.admin.info.server_version, "redis": lab.radmin.info("server")["redis_version"],
            "vault": run(["/tool/vault", "version"]).stdout.strip(),
            "results": results, "live_specimen_regressions": regressions,
        }
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
