# SPDX-License-Identifier: Apache-2.0
"""Trusted one-shot adapter for a dedicated observation, probe or correction identity."""

import argparse
from datetime import datetime
import json
import math
import re
import time
from pathlib import Path
import sys
from urllib.request import urlopen
from urllib.error import HTTPError
from uuid import UUID

from .core import key_of, require
from .discovery import PG_INSTANCE, pg_inventory, redis_inventory


PG_PRESENT = """
    SELECT EXISTS (
        SELECT 1 FROM pg_stat_activity WHERE pid=%s AND backend_start=%s
        AND usename=%s AND datname=%s AND backend_type='client backend'
    )
"""


def session_args(target):
    pid = target["pid"]
    require(type(pid) is int and 0 < pid <= 2147483647, "invalid backend pid")
    started = datetime.fromisoformat(target["backend_start"])
    require(started.tzinfo is not None, "backend time requires time zone")
    return pid, started, target["role"], target["database"]


def pg_session(settings, request):
    import psycopg

    target = request["target"]
    with psycopg.connect(settings["dsn"], connect_timeout=3, autocommit=True,
                         options="-c statement_timeout=5500") as conn:
        instance = conn.execute(PG_INSTANCE).fetchone()[0]
        if instance != request["instance"]:
            return instance, None
        if request["mode"] == "observe":
            if not conn.execute("SELECT pg_has_role(current_user, 'pg_read_all_stats', 'USAGE')").fetchone()[0]:
                return instance, None
            return instance, conn.execute(PG_PRESENT, session_args(target)).fetchone()[0]
        action = str(UUID(request["request_id"]))
        args = (request["scope"], request["grant"], request["generation"], request["operation"],
                target["epoch"], request["instance"], *session_args(target), action)
        status = conn.execute(
            "SELECT authority_reconcile.terminate(%s,%s,%s,%s,%s,%s,%s,%s,%s::name,%s::name,%s::uuid)", args
        ).fetchone()[0]
        return instance, status


def pg_login(settings, request):
    from psycopg import OperationalError, connect
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    target = request["target"]
    # Both sessions target the same endpoint; a distinct identity establishes
    # the instance before and after the fresh login probe.
    fields = ("host", "hostaddr", "port", "dbname")
    inspector = conninfo_to_dict(settings["instance_dsn"])
    probe = conninfo_to_dict(settings["dsn"])
    require(all(inspector.get(k) == probe.get(k) for k in fields)
            and probe.get("user") == target["role"], "login probe endpoint mismatch")
    with connect(make_conninfo(**inspector), connect_timeout=3, autocommit=True) as verifier:
        instance = verifier.execute(PG_INSTANCE).fetchone()[0]
        if instance != request["instance"]:
            return instance, None
        try:
            with connect(make_conninfo(**probe), connect_timeout=3, autocommit=True) as conn:
                accepted = conn.execute("SELECT current_user").fetchone()[0] == target["role"]
        except OperationalError as error:
            # libpq startup errors can lack SQLSTATE. Require an explicit
            # password diagnostic and a successful same-endpoint control.
            role = target["role"]
            if (error.sqlstate != "28P01"
                    and f'password authentication failed for user "{role}"' not in str(error)):
                return instance, None
            accepted = False
        # A fresh connection checks that the endpoint still selects the same
        # postmaster. This samples stability without asserting a snapshot.
        with connect(make_conninfo(**inspector), connect_timeout=3, autocommit=True) as after:
            if after.execute(PG_INSTANCE).fetchone()[0] != instance:
                return instance, None
        return instance, accepted


def redis_acl(settings, request):
    import redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    user = request["target"]["user"]
    key = request["target"]["key"]
    with redis.Redis.from_url(settings["url"], socket_connect_timeout=3, socket_timeout=3,
                              retry=Retry(NoBackoff(), 0), single_connection_client=True) as conn:
        instance = conn.info("server")["run_id"]
        if instance != request["instance"]:
            return instance, None
        denied = (
            "This user has no permissions to run the 'get' command",
            f"This user has no permissions to access the '{key}' key",
        )
        try:
            answer = conn.execute_command("ACL", "DRYRUN", user, "GET", key)
        except redis.ResponseError as error:
            message = str(error)
            if message in (*denied, f"User '{user}' not found"):
                return instance, False
            return instance, None
        if isinstance(answer, bytes):
            answer = answer.decode("utf-8", errors="replace")
        if answer == "OK":
            return instance, True
        return instance, False if answer in denied else None



def redis_probe(settings, request):
    import redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    def connection(url, *, single):
        return redis.Redis.from_url(url, socket_connect_timeout=3, socket_timeout=3,
                                    retry=Retry(NoBackoff(), 0), single_connection_client=single)

    target = request["target"]
    # A lazy probe acquires its socket on GET. Eager single-connection
    # construction can authenticate before the refusal handler is active.
    with (connection(settings["identity_url"], single=True) as inspector,
          connection(settings["url"], single=False) as probe):
        for member in ("host", "port", "db", "path"):
            require(inspector.connection_pool.connection_kwargs.get(member)
                    == probe.connection_pool.connection_kwargs.get(member), "Redis probe endpoint mismatch")
        require(probe.connection_pool.connection_kwargs.get("username") == target["user"], "wrong Redis probe user")
        instance = inspector.info("server")["run_id"]
        if instance != request["instance"]:
            return instance, None
        try:
            result = True if probe.get(target["key"]) is not None else None
        except (redis.exceptions.AuthenticationError, redis.exceptions.NoPermissionError):
            result = False
        if inspector.info("server")["run_id"] != instance:
            return instance, None
        return instance, result


def vault_rotation(settings, rule):
    # The audit sink already HMACs sensitive Vault fields. Consume only
    # allowlisted response metadata, never static-creds or token material.
    try:
        with urlopen(settings["health_url"], timeout=3) as response:
            cluster = json.load(response)["cluster_id"]
    except HTTPError:
        return {}
    if cluster != rule["instance"]:
        return {}
    kind = rule.get("event", "rotation")
    lease_paths = {"lease-renew": "sys/leases/renew", "lease-revoke": "sys/leases/revoke"}
    require(kind == "rotation" or (kind in lease_paths and rule["path"] == lease_paths[kind]
            and isinstance(rule.get("lease_hash"), str) and re.fullmatch(r"hmac-sha256:[0-9a-f]{64}", rule["lease_hash"])),
            "lease rule requires the exact audit lease hash and path")
    last = None
    with Path(settings["audit_file"]).open("rb") as audit:
        # Bound the scan. An unmatched event outside this window is unknown.
        audit.seek(max(0, audit.seek(0, 2) - 2_000_000))
        if audit.tell():
            audit.readline()
        for line in audit:
            event = json.loads(line)
            request = event.get("request") or {}
            if kind != "rotation" and (request.get("data") or {}).get("lease_id") != rule["lease_hash"]:
                continue
            if (event.get("type") == "response" and event.get("request", {}).get("path") == rule["path"]
                    and not event.get("error") and not (event.get("response", {}).get("data") or {}).get("error")):
                at = event.get("time", "")
                if isinstance(at, str) and len(at) < 50:
                    datetime.fromisoformat(at)
                    last = at
    return {"recorded": last is not None, "event_time": last, "actual_instance": cluster, "event": kind}


def file_issuer(settings, request):
    witness = json.loads(Path(settings["file"]).read_text())
    if witness.get("key") != key_of(request):
        return witness.get("instance"), None, None
    expires = witness.get("valid_until")
    if type(expires) not in (int, float) or not math.isfinite(expires) or expires < time.time():
        return witness.get("instance"), None, None
    if type(witness.get("current")) is not bool:
        return witness.get("instance"), None, None
    return witness.get("instance"), witness["current"], expires


HANDLERS = {
    "pg-session": pg_session, "pg-login": pg_login, "redis-acl": redis_acl,
    "file-issuer": file_issuer, "redis-get": redis_probe,
}


def pg_joint(settings, request):
    import psycopg
    from psycopg.types.json import Jsonb

    with psycopg.connect(settings["dsn"], connect_timeout=3, autocommit=True,
                         options="-c statement_timeout=5500") as conn:
        instance = conn.execute(PG_INSTANCE).fetchone()[0]
        if instance != request["instance"]:
            return {"instance": instance}
        row = conn.execute(
            "SELECT sequence, captured_at, states FROM counterfoil_joint.capture(%s)", (Jsonb(request),)
        ).fetchone()
        if row is None:
            return {"instance": instance}
        return dict(zip(("sequence", "captured_at", "states"), row), instance=instance)


def handle(config, message):
    mode = message["mode"]
    require(mode == config["mode"], "worker principal lacks requested authority")
    if mode == "inventory":
        request = message["binding"]
        handlers = {"pg-inventory": pg_inventory, "redis-inventory": redis_inventory}
        require(config["kind"] in handlers and request in config["allow"],
                "inventory binding outside worker policy")
        return dict(handlers[config["kind"]](config["backend"], request),
                    source=config["source"], binding=request)
    if mode == "joint":
        request = message["binding"]
        require(request in config["allow"], "joint capture binding outside worker policy")
        if config["kind"] == "pg-joint":
            capture = pg_joint(config["backend"], request)
        else:
            require(config["kind"] == "file-joint", "unsupported joint capture adapter")
            capture = json.loads(Path(config["backend"]["file"]).read_text())
            require(capture.get("binding") == request, "joint capture binding mismatch")
        return {"binding": request, "source": config["source"],
                "actual_instance": capture.get("instance"), "sequence": capture.get("sequence"),
                "captured_at": capture.get("captured_at"), "states": capture.get("states")}
    if mode == "rotation":
        key = key_of(message)
        allowed = next((rule for rule in config["allow"] if rule["key"] == key), None)
        require(allowed is not None, "authority key outside worker policy")
        return dict(vault_rotation(config["backend"], allowed), source=config["source"], authority_key=key)
    binding = {k: message[k] for k in (*key_of(message), "gate", "instance", "target")}
    require(binding in config["allow"], "authority binding outside worker policy")
    kind = config["kind"]
    require((mode, kind) in {("observe", "pg-session"), ("observe", "redis-acl"), ("observe", "file-issuer"),
                             ("probe", "pg-login"), ("probe", "redis-get"), ("correct", "pg-session")},
            "unsupported authority for adapter")
    instance, result, *expiry = HANDLERS[kind](config["backend"], message)
    reply = dict(source=config["source"], binding=binding, actual_instance=instance, measurement=kind)
    if mode == "correct":
        reply.update(request_id=message["request_id"],
                     status=(result if result in {"accepted", "rejected"}
                             else "rejected" if instance != request["instance"] else "unresolved"))
    else:
        reply["state"] = result
        if expiry and expiry[0] is not None:
            reply["valid_until"] = expiry[0]
    return reply


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(65537)
        require(len(raw) <= 65536, "request too large")
        parsed = json.loads(raw)
        reply = handle(json.loads(args.config.read_text()), parsed)
        print(json.dumps(reply))
        return 0
    except Exception as error:
        # Backend errors may contain DSNs or login values.
        print(f"{parser.prog}: {type(error).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
