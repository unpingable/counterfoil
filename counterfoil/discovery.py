"""Bounded PostgreSQL and Redis authority discovery."""

from datetime import datetime
import time

from .core import key_of


LIMIT = 100

PG_INSTANCE = """
    SELECT system_identifier::text || '/' || extract(epoch FROM pg_postmaster_start_time())::text
    FROM pg_control_system()
"""


def inventory_binding(spec):
    rule = spec["inventory"]
    fields = ("instance", "role") if rule.get("kind") == "redis" else ("instance", "role", "database")
    return dict(key_of(spec), **{field: rule[field] for field in fields})


def pg_inventory(settings, request):
    import psycopg

    with psycopg.connect(settings["dsn"], connect_timeout=3, autocommit=True,
                         options="-c statement_timeout=5500") as conn:
        instance = conn.execute(PG_INSTANCE).fetchone()[0]
        if instance != request["instance"] or not conn.execute(
            "SELECT pg_has_role(current_user, 'pg_read_all_stats', 'USAGE')"
        ).fetchone()[0]:
            return {"instance": instance}
        role, database = request["role"], request["database"]
        result = conn.execute("""
            WITH target AS (SELECT oid FROM pg_roles WHERE rolname = %s)
            SELECT
              ARRAY(SELECT jsonb_build_object('pid', pid, 'started_at',
                          to_char(backend_start AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'))
                    FROM pg_stat_activity WHERE usename=%s AND datname=%s
                    AND backend_type='client backend' AND pid<>pg_backend_pid()
                    ORDER BY backend_start, pid LIMIT %s),
              ARRAY(SELECT member.rolname::text FROM pg_auth_members m
                    JOIN pg_roles member ON member.oid=m.member
                    JOIN pg_roles granted ON granted.oid=m.roleid
                    WHERE granted.oid=target.oid ORDER BY member.rolname LIMIT %s),
              ARRAY(SELECT jsonb_build_object('role', r.rolname, 'inherits', pg_has_role(r.oid,target.oid,'USAGE'),
                                             'can_set_role', pg_has_role(r.oid,target.oid,'SET'))
                    FROM pg_roles r WHERE r.oid<>target.oid AND NOT r.rolsuper
                    AND pg_has_role(r.oid,target.oid,'MEMBER') ORDER BY r.rolname LIMIT %s),
              ARRAY(SELECT jsonb_build_object('kind', CASE d.deptype
                      WHEN 'o' THEN 'owner' WHEN 'a' THEN 'acl' ELSE 'policy' END,
                      'object', pg_describe_object(d.classid,d.objid,d.objsubid))
                    FROM pg_shdepend d WHERE d.refclassid='pg_authid'::regclass AND d.refobjid=target.oid
                    AND d.dbid=(SELECT oid FROM pg_database WHERE datname=current_database())
                    AND d.deptype IN ('o','a','r')
                    ORDER BY d.classid,d.objid,d.objsubid,d.deptype LIMIT %s)
            FROM target WHERE current_database()=%s
        """, (role, role, database, LIMIT + 1, LIMIT + 1, LIMIT + 1, LIMIT + 1, database)).fetchone()
    if result is None:
        return {"instance": instance}
    return dict(zip(("sessions", "members", "role_access", "objects"), (rows[:LIMIT] for rows in result)),
                instance=instance, truncated=any(len(rows) > LIMIT for rows in result))


def redis_inventory(settings, request):
    import redis
    from redis.backoff import NoBackoff
    from redis.retry import Retry

    with redis.Redis.from_url(settings["url"], socket_connect_timeout=3, socket_timeout=3,
                              retry=Retry(NoBackoff(), 0), single_connection_client=True,
                              decode_responses=True) as conn:
        instance = conn.info("server")["run_id"]
        if instance != request["instance"]:
            return {"instance": instance}
        clients = []
        for client in conn.client_list(_type="normal"):
            if client.get("user") == request["role"]:
                clients.append({"id": int(client["id"]), "age_seconds": int(client["age"])})
    clients.sort(key=lambda client: client["id"])
    return {"instance": instance, "sessions": clients[:LIMIT], "members": [],
            "truncated": len(clients) > LIMIT}


def stamp(value):
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.timestamp() if parsed.tzinfo is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def lifecycle_metadata(events, now):
    latest = {}
    for event in events:
        if event["kind"] != "rotation-metadata":
            continue
        report = event["data"]
        at = stamp(report.get("event_time"))
        kind = report.get("event", "rotation")
        if report.get("recorded") and at is not None and at <= now:
            latest[kind] = max(latest.get(kind, at), at)
    return {"rotation_at": latest.get("rotation"),
            "lifecycle": [{"kind": kind, "at": latest[kind]} for kind in ("lease-renew", "lease-revoke")
                          if kind in latest]}


def summarize_inventory(spec, events, now=None):
    now = time.time() if now is None else now
    metadata = lifecycle_metadata(events, now)
    rule = spec.get("inventory")
    if rule is None:
        return {"coverage": "not-configured", **metadata}
    samples = [e["data"] for e in events if e["kind"] == "inventory"]
    kind = rule.get("kind", "postgresql")
    result = {"coverage": "unavailable", "role": rule["role"], "backend": kind, **metadata}
    if kind == "postgresql":
        result["database"] = rule["database"]
    if not samples:
        return result
    sample = samples[-1]
    if not 0 <= now - sample["sampled_at"] <= rule["max_age"]:
        return dict(result, coverage="stale")
    if "sessions" not in sample:
        return result
    rotation = lifecycle_metadata(events, sample["sampled_at"])["rotation_at"]
    sessions = [dict(session, relative_to_rotation=(
        "unknown" if rotation is None or kind == "redis" else
        "predates-rotation" if stamp(session["started_at"]) < rotation else "at-or-after-rotation"
    )) for session in sample["sessions"]]
    return dict(result, coverage="truncated" if sample["truncated"] else "sampled",
                sampled_at=sample["sampled_at"], sessions=sessions, members=sample["members"],
                role_access=sample.get("role_access"), objects=sample.get("objects"))


def valid_inventory(reply, *, redis=False):
    sessions, members = reply.get("sessions"), reply.get("members")
    def valid_session(session):
        if not isinstance(session, dict):
            return False
        if redis:
            return (set(session) == {"id", "age_seconds"} and type(session["id"]) is int
                    and session["id"] > 0 and type(session["age_seconds"]) is int and session["age_seconds"] >= 0)
        return (set(session) == {"pid", "started_at"} and type(session["pid"]) is int
                and session["pid"] > 0 and stamp(session["started_at"]) is not None)

    if not redis:
        roles, objects = reply.get("role_access"), reply.get("objects")
        if not (isinstance(roles, list) and len(roles) <= LIMIT
                and all(isinstance(r, dict) and set(r) == {"role", "inherits", "can_set_role"}
                        and isinstance(r["role"], str) and type(r["inherits"]) is bool
                        and type(r["can_set_role"]) is bool for r in roles)
                and isinstance(objects, list) and len(objects) <= LIMIT
                and all(isinstance(o, dict) and set(o) == {"kind", "object"}
                        and o["kind"] in ("owner", "acl", "policy") and isinstance(o["object"], str)
                        for o in objects)):
            return False
    return (isinstance(sessions, list) and len(sessions) <= LIMIT
            and all(valid_session(s) for s in sessions)
            and isinstance(members, list) and len(members) <= LIMIT
            and all(isinstance(member, str) and member for member in members)
            and type(reply.get("truncated")) is bool)
