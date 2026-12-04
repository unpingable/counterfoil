"""Observation-only retirement tracking over the existing authority ledger."""

from .core import require
from .core import key_of
from .impact import describe_key, impact


def snapshot(report):
    records = []
    for record in report["roots"] + report["dependents"]:
        inventory = record["inventory"]
        records.append({
            "key": key_of(record), "declaration": describe_key(record), "effective": record["effective"],
            "inventory": inventory["coverage"],
            "sessions": [dict(id=session["id"]) if "id" in session else session
                         for session in inventory["sessions"]] if "sessions" in inventory else None,
            "members": inventory.get("members"), "rotation_at": inventory.get("rotation_at"),
            "role_access": inventory.get("role_access"), "objects": inventory.get("objects"),
            "lifecycle": inventory.get("lifecycle"),
            "obligations": record["obligations"], "unresolved_gates": record["unresolved_gates"],
            "unresolved_paths": record["unresolved_paths"], "basis": record["basis"],
        })
    return {"state": report["retirement"], "blockers": report["retirement_blockers"],
            "unresolved_links": report["unresolved_links"], "records": records}


def tracked_grants(db):
    return {(key["grant"], key["generation"]) for _, _, key, _ in db.retirement_events()}


def retirement(db, grant, generation, *, start=False, update=False):
    report = impact(db, grant, generation)
    current = snapshot(report)
    events = [(event, revision, data) for event, revision, key, data in db.retirement_events()
              if (key["grant"], key["generation"]) == (grant, generation)]
    if not events:
        require(start, "retirement tracking has not started")
        event = db.record(report["roots"][0]["revision"], "retirement-start", current)
        return {"schema": "authority.retirement.v1", "tracking": event, "baseline": current,
                "current": current, "changed": False}
    event, revision, baseline = events[0]
    if update and events[-1][2] != current:
        db.record(revision, "retirement-transition", current)
    return {"schema": "authority.retirement.v1", "tracking": event,
            "baseline": baseline, "current": current, "changed": baseline != current}


def render_retirement(result):
    before, after = result["baseline"], result["current"]
    lines = [f'Retirement: {after["state"]} (baseline: {before["state"]})']
    if after["blockers"]:
        lines.extend(f"  Unresolved: {blocker}" for blocker in after["blockers"])
    for heading, state in (("Before", before), ("Now", after)):
        lines.extend(["", heading])
        for record in state["records"]:
            sessions = record["sessions"]
            count = "unknown" if sessions is None else str(len(sessions))
            lines.append(f'  {record["declaration"]}: {record["effective"]}, '
                         f'sessions observed: {count}, inventory {record["inventory"]}')
    return "\n".join(lines) + "\n"
