#!/usr/bin/env python3
"""Run two local Vault/PostgreSQL password-rotation histories."""

import argparse
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import tempfile
import time

ROLE = "specimen"
READ = "SELECT value FROM public.fixture"
ROTATION = """ALTER ROLE "{{name}}" PASSWORD '{{password}}'"""


def session_verdict(evidence):
    if evidence is None:
        return "unresolved"
    present = evidence["backend_present"]
    usable = evidence["same_connection_read"]
    if present is True and usable is True:
        return "present-and-usable"
    if present is False and usable in (False, None):
        return "closed"
    return "unresolved"


def wait_for(predicate, phase, process=None):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            raise RuntimeError(f"{phase}: child exited with status {process.returncode}")
        if predicate():
            return
        time.sleep(0.1)
    raise RuntimeError(f"{phase}: deadline expired")


@contextmanager
def daemon(argv, cwd, env=None):
    with subprocess.Popen(
        argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            yield proc
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def reserve_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def vault_request(port, token, path, data=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=4)
    try:
        conn.request(
            "GET" if data is None else "POST", "/v1/" + path,
            body=None if data is None else json.dumps(data),
            headers={"X-Vault-Token": token, "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        body = response.read()
        if not 200 <= response.status < 300:
            raise RuntimeError(f"Vault {path}: HTTP {response.status}")
        return json.loads(body) if body else None
    finally:
        conn.close()


def sql_value(conn, stmt, params=None):
    return conn.execute(stmt, params).fetchone()[0]


def session_present(admin, identity):
    return sql_value(
        admin,
        """SELECT EXISTS (
            SELECT FROM pg_stat_activity
            WHERE pid = %s AND backend_start = %s AND usename = %s
                AND datname = current_database()
        )""",
        (identity["pid"], identity["backend_start"], ROLE),
    )


def read_same_connection(conn, identity, psycopg):
    try:
        pid, value = conn.execute(
            "SELECT pg_backend_pid(), (" + READ + ")"
        ).fetchone()
    except psycopg.OperationalError as err:
        if err.sqlstate == "57P01" or conn.broken:
            return False
        raise
    if pid != identity["pid"] or value != 42:
        raise RuntimeError("session read returned an unexpected identity or value")
    return True


def probe_login(connect, password, psycopg):
    try:
        with connect(ROLE, password):
            return "accepted"
    except psycopg.OperationalError as err:
        # libpq may omit SQLSTATE for startup failures. The server uses C messages.
        if (err.sqlstate == "28P01"
                or f'password authentication failed for user "{ROLE}"' in str(err)):
            return "password-rejected"
        raise


def run_history(args, keep_open, record, psycopg):
    with tempfile.TemporaryDirectory(prefix="authority-session-") as tmp, ExitStack() as stack:
        directory = Path(tmp)
        data = directory / "pgdata"
        admin_password = secrets.token_hex(24)
        pwfile = directory / "init-password"
        pwfile.write_text(admin_password + "\n")
        token = secrets.token_hex(24)
        pg_port = reserve_port()
        vault_port = reserve_port()
        while vault_port == pg_port:
            vault_port = reserve_port()

        def connect(user, password):
            return psycopg.connect(
                host="127.0.0.1", port=pg_port, dbname="postgres", user=user,
                password=password, sslmode="disable", connect_timeout=2,
                autocommit=True, options="-c statement_timeout=4000",
            )

        record["phase"] = "initialize-postgresql"
        init_args = [args.pg_bin / "initdb", "-D", data, "-U", "postgres",
                     "-A", "scram-sha-256", "--locale=C", "--pwfile", pwfile]
        if args.pg_share_dir:
            init_args.extend(["-L", args.pg_share_dir])
        subprocess.run(init_args, check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=60)
        pwfile.unlink()
        postgres = stack.enter_context(daemon(
            [args.pg_bin / "postgres", "-D", data, "-h", "127.0.0.1",
             "-p", str(pg_port), "-k", directory, "-c", "lc_messages=C"], tmp
        ))

        def pg_ready():
            try:
                with connect("postgres", admin_password):
                    return True
            except psycopg.OperationalError:
                return False

        wait_for(pg_ready, "PostgreSQL startup", postgres)
        admin = stack.enter_context(connect("postgres", admin_password))
        record["system_identifier"] = sql_value(
            admin, "SELECT system_identifier FROM pg_control_system()"
        )
        record["server_started_at"] = sql_value(
            admin, "SELECT pg_postmaster_start_time()"
        ).isoformat()
        from psycopg import sql
        admin.execute(sql.SQL("CREATE ROLE specimen LOGIN PASSWORD {}").format(
            sql.Literal(secrets.token_hex(24))
        ))
        admin.execute("CREATE TABLE public.fixture (value integer NOT NULL)")
        admin.execute("INSERT INTO public.fixture VALUES (42)")
        admin.execute("GRANT SELECT ON public.fixture TO specimen")

        record["phase"] = "configure-vault"
        vault = stack.enter_context(daemon(
            [args.vault, "server", "-dev", "-dev-no-store-token",
             "-dev-listen-address", f"127.0.0.1:{vault_port}"], tmp,
            env=dict(os.environ, VAULT_DEV_ROOT_TOKEN_ID=token)
        ))

        def request(path, payload=None):
            return vault_request(vault_port, token, path, payload)

        def vault_ready():
            try:
                return request("auth/token/lookup-self")["data"]["id"] == token
            except OSError:
                return False

        wait_for(vault_ready, "Vault startup", vault)
        request("sys/mounts/database", {"type": "database"})
        request("database/config/local", {
            "plugin_name": "postgresql-database-plugin",
            "connection_url": f"postgresql://{{{{username}}}}:{{{{password}}}}@127.0.0.1:{pg_port}/postgres?sslmode=disable",
            "username": "postgres",
            "password": admin_password,
            "allowed_roles": ROLE,
        })
        request("database/static-roles/" + ROLE, {
            "db_name": "local", "username": ROLE,
            "rotation_period": "24h", "rotation_statements": [ROTATION],
        })

        record["phase"] = "establish-pre-rotation-session"
        old = request("database/static-creds/" + ROLE)["data"]
        tracked = stack.enter_context(connect(ROLE, old["password"]))
        identity = {
            "pid": tracked.info.backend_pid,
            "backend_start": sql_value(
                tracked, "SELECT backend_start FROM pg_stat_activity WHERE pid = pg_backend_pid()"
            ),
        }
        record["session"] = {
            "role": ROLE, "generation": "pre-rotation", "pid": identity["pid"],
            "backend_start": identity["backend_start"].isoformat(),
        }
        if not session_present(admin, identity) or sql_value(tracked, READ) != 42:
            raise RuntimeError("pre-rotation session could not exercise fixture authority")
        if not keep_open:
            tracked.close()
            wait_for(lambda: not session_present(admin, identity), "pre-rotation close")

        record["phase"] = "rotate-and-probe-new-logins"
        request("database/rotate-role/" + ROLE, {})
        new = request("database/static-creds/" + ROLE)["data"]
        if old["password"] == new["password"]:
            raise RuntimeError("Vault returned the same password after rotation")
        record["vault_rotation"] = {
            "result": "completed",
            "before": old["last_vault_rotation"], "after": new["last_vault_rotation"],
        }
        old_login = probe_login(connect, old["password"], psycopg)
        new_login = probe_login(connect, new["password"], psycopg)
        record["restricted_input"] = {
            "rotation": record["vault_rotation"]["result"],
            "old_fresh_login": old_login,
            "new_fresh_login": new_login,
            "session_evidence": None,
        }
        record["restricted_verdict"] = session_verdict(record["restricted_input"]["session_evidence"])

        record["phase"] = "sample-tracked-session"
        # Controller exercises the retained connection. The native observer
        # independently checks the previously recorded backend identity.
        usable = read_same_connection(tracked, identity, psycopg) if keep_open else None
        present = session_present(admin, identity)
        record["checkpoint"] = {
            "at": datetime.now(timezone.utc).isoformat(),
            "backend_present": present, "same_connection_read": usable,
        }
        record["checkpoint"]["verdict"] = session_verdict(record["checkpoint"])

        if keep_open and present:
            record["phase"] = "native-termination-control"
            terminated = sql_value(
                admin, "SELECT pg_terminate_backend(%s, 5000)", (identity["pid"],)
            )
            wait_for(lambda: not session_present(admin, identity), "backend exit")
            present = session_present(admin, identity)
            usable = read_same_connection(tracked, identity, psycopg)
            record["termination"] = {
                "at": datetime.now(timezone.utc).isoformat(),
                "termination_confirmed": terminated,
                "backend_present": present, "same_connection_read": usable,
            }
            record["termination"]["verdict"] = session_verdict(record["termination"])
        record["phase"] = "complete"


def evaluate(a, b):
    restricted = a["restricted_input"]
    if restricted != b["restricted_input"]:
        return "inconclusive-non-equivalent-inputs"
    if restricted["new_fresh_login"] != "accepted":
        return "inconclusive-new-login-control"
    if restricted["old_fresh_login"] != "password-rejected":
        return "divergence-hypothesis-failed-old-login"
    if [a["restricted_verdict"], b["restricted_verdict"]] != ["unresolved", "unresolved"]:
        return "inference-rule-failed"
    if b["checkpoint"]["backend_present"]:
        return "inconclusive-closed-history-control"
    if a["checkpoint"]["same_connection_read"] is not True:
        if a["checkpoint"]["backend_present"]:
            return "inconclusive-session-read"
        return "divergence-hypothesis-failed-no-surviving-read"
    if not a["checkpoint"]["backend_present"]:
        return "inconclusive-native-observation-conflict"
    if [a["checkpoint"]["verdict"], b["checkpoint"]["verdict"]] != ["present-and-usable", "closed"]:
        return "inference-rule-failed"
    termination = a["termination"]
    if not termination["termination_confirmed"] or termination["same_connection_read"] is not False:
        return "inconclusive-termination-control"
    if termination["verdict"] != "closed":
        return "inference-rule-failed"
    return "supported-in-this-fixture"


def interrupt(signum, _frame):
    raise SystemExit(128 + signum)


def main():
    import psycopg

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pg-bin", type=Path, required=True)
    parser.add_argument("--pg-share-dir", type=Path)
    parser.add_argument("--vault", type=Path, required=True)
    args = parser.parse_args()
    for arg in ("pg_bin", "pg_share_dir", "vault"):
        path = getattr(args, arg)
        if path is not None:
            setattr(args, arg, path.resolve())

    # Prevent ambient PostgreSQL and Vault configuration from routing probes
    # to an operator's services or changing authentication parameters.
    for name in tuple(os.environ):
        if name.startswith(("PG", "VAULT_")):
            del os.environ[name]
    os.environ["LC_ALL"] = "C"
    signal.signal(signal.SIGTERM, interrupt)

    report = {
        "versions": {
            "postgresql": subprocess.check_output(
                [args.pg_bin / "postgres", "--version"], text=True
            ).strip(),
            "vault": subprocess.check_output([args.vault, "version"], text=True).strip(),
            "psycopg": psycopg.__version__,
        },
        "histories": {"A": {}, "B": {}},
    }
    for key, keep_open in (("A", True), ("B", False)):
        record = report["histories"][key]
        try:
            run_history(args, keep_open, record, psycopg)
        except (RuntimeError, OSError, subprocess.SubprocessError, psycopg.Error) as err:
            # Library messages and subprocess arguments may contain credentials.
            record["error"] = type(err).__name__
            if isinstance(err, RuntimeError):
                record["detail"] = str(err)
            report["semantic_result"] = "inconclusive-apparatus-error"
            break
    else:
        report["semantic_result"] = evaluate(*report["histories"].values())

    print(json.dumps(report, indent=2))
    return 0 if report["semantic_result"] == "supported-in-this-fixture" else 1


if __name__ == "__main__":
    raise SystemExit(main())
