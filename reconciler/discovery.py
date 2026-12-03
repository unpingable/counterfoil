"""Bounded discovery of PostgreSQL sessions and direct role membership."""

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
    return dict(key_of(spec), **{field: rule[field] for field in ("instance", "role", "database")})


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
        sessions, memberships = conn.execute("""
            SELECT
              ARRAY(SELECT jsonb_build_object('pid', pid, 'started_at',
                          to_char(backend_start AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'))
                    FROM pg_stat_activity WHERE usename=%s AND datname=%s
                    AND backend_type='client backend' AND pid<>pg_backend_pid()
                    ORDER BY backend_start, pid LIMIT %s),
              ARRAY(SELECT member.rolname::text FROM pg_auth_members m
                    JOIN pg_roles member ON member.oid=m.member
                    JOIN pg_roles granted ON granted.oid=m.roleid
                    WHERE granted.rolname=%s ORDER BY member.rolname LIMIT %s)
        """, (role, database, LIMIT + 1, role, LIMIT + 1)).fetchone()
    return {"instance": instance, "sessions": sessions[:LIMIT], "members": memberships[:LIMIT],
            "truncated": len(sessions) > LIMIT or len(memberships) > LIMIT}


def stamp(value):
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.timestamp() if parsed.tzinfo is not None else None
    except (TypeError, ValueError, OverflowError):
        return None


def summarize_inventory(spec, events, now=None):
    now = time.time() if now is None else now
    rule = spec.get("inventory")
    if rule is None:
        return {"coverage": "not-configured"}
    samples = [e["data"] for e in events if e["kind"] == "inventory"]
    result = {"coverage": "unavailable", "role": rule["role"], "database": rule["database"]}
    if not samples:
        return result
    sample = samples[-1]
    if not 0 <= now - sample["sampled_at"] <= rule["max_age"]:
        return dict(result, coverage="stale")
    if "sessions" not in sample:
        return result
    rotations = {}
    for event in events:
        if event["kind"] == "rotation-metadata":
            report = event["data"]
            rotations[report["source"]] = report
    times = [stamp(r.get("event_time")) for r in rotations.values() if r.get("recorded")]
    times = [at for at in times if at is not None and at <= sample["sampled_at"]]
    rotation = max(times, default=None)
    sessions = [dict(session, relative_to_rotation=(
        "unknown" if rotation is None else
        "predates-rotation" if stamp(session["started_at"]) < rotation else "at-or-after-rotation"
    )) for session in sample["sessions"]]
    return dict(result, coverage="truncated" if sample["truncated"] else "sampled",
                sampled_at=sample["sampled_at"], sessions=sessions, members=sample["members"],
                rotation_at=rotation)


def valid_inventory(reply):
    sessions, members = reply.get("sessions"), reply.get("members")
    return (isinstance(sessions, list) and len(sessions) <= LIMIT
            and all(isinstance(s, dict) and set(s) == {"pid", "started_at"}
                    and type(s["pid"]) is int and s["pid"] > 0 and stamp(s["started_at"]) is not None
                    for s in sessions)
            and isinstance(members, list) and len(members) <= LIMIT
            and all(isinstance(member, str) and member for member in members)
            and type(reply.get("truncated")) is bool)
