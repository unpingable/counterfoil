"""Read-only impact analysis over exact, declared authority relationships."""

from collections import defaultdict, deque
from datetime import datetime, timezone

from .core import KEY_FIELDS, require
from .discovery import summarize_inventory
from .service import status


def identity(key):
    return tuple(key[field] for field in KEY_FIELDS)


def impact(db, grant, generation):
    keys = db.keys()
    declarations = {identity(key): db.intent(key) for key in keys}
    roots = {identity(key) for key in keys if key["grant"] == grant and key["generation"] == generation}
    require(roots, "unknown grant generation")

    consumers = defaultdict(set)
    uncertain = []
    for consumer, (_, spec) in declarations.items():
        links = spec.get("dependencies", [])
        if not isinstance(links, list):
            continue
        for link in links:
            if not isinstance(link, dict) or link.get("relation") not in {"depends-on", "derived-from"}:
                continue
            if all(isinstance(link.get(field), str) and link[field] for field in KEY_FIELDS):
                target = identity(link)
                if target in declarations:
                    consumers[target].add(consumer)
                    continue
            uncertain.append((consumer, link))

    reached = set(roots)
    pending = deque(sorted(roots))
    while pending:
        for consumer in sorted(consumers[pending.popleft()] - reached):
            reached.add(consumer)
            pending.append(consumer)

    records = {}
    for key in sorted(reached):
        revision, spec = declarations[key]
        assessment = status(db, revision, spec)
        records[key] = {field: spec[field] for field in KEY_FIELDS}
        records[key].update(
            subject=spec["subject"], revision=revision, effective=assessment["effective"],
            intended=spec["intended"], inventory=summarize_inventory(spec, db.events(revision)),
            basis=assessment["basis"], witness_gate=assessment["witness_gate"],
            obligations=assessment["obligations"],
            unresolved_paths=[path["gates"] for path in assessment["paths"]
                              if path["state"] == "unresolved"],
            unresolved_gates=sorted(gate for gate, evidence in assessment["gates"].items()
                                    if evidence["state"] is None),
        )

    reached_grants = {key[0] for key in reached}
    unresolved = [
        {"declaration": dict(zip(KEY_FIELDS, consumer)), "link": link}
        for consumer, link in uncertain
        if consumer in reached or (isinstance(link.get("grant"), str) and link["grant"] in reached_grants)
    ]
    blockers = retirement_blockers([records[key] for key in sorted(roots)],
                                  [records[key] for key in sorted(reached - roots)], unresolved)
    return {
        "schema": "authority.impact.v1",
        "roots": [records[key] for key in sorted(roots)],
        "dependents": [records[key] for key in sorted(reached - roots)],
        "unresolved_links": unresolved,
        "discovery_coverage": "partial",
        "retirement": "unestablished" if blockers else "sampled-closure-in-declared-scope",
        "retirement_blockers": blockers,
    }


def retirement_blockers(roots, dependents, unresolved):
    reasons = set()
    if unresolved:
        reasons.add("Unresolved dependency links")
    if any(record["intended"] != "retired" for record in roots):
        reasons.add("Retirement intent is missing for a root declaration")
    if any(record["effective"] != "closed" for record in roots + dependents):
        reasons.add("Declared paths have no verified sampled closure")
    if any(o["state"] == "pending" for record in roots + dependents for o in record["obligations"]):
        reasons.add("Pending obligations need an independent resolution")
    if any(root["inventory"]["coverage"] == "not-configured" for root in roots):
        reasons.add("Root discovery is not configured")
    for record in roots + dependents:
        inventory = record["inventory"]
        if inventory["coverage"] in {"unavailable", "stale", "truncated"}:
            reasons.add("Backend inventory is unavailable, stale, or truncated")
        if inventory.get("sessions"):
            reasons.add("Backend role still has sessions with unassigned credential generation")
        if inventory.get("members") or inventory.get("role_access"):
            reasons.add("Other PostgreSQL roles have direct or indirect membership in a discovered role")
        if inventory.get("backend") == "postgresql" and inventory["coverage"] == "sampled":
            if inventory.get("role_access") is None:
                reasons.add("PostgreSQL role and object discovery needs a new sample")
            elif inventory.get("objects"):
                reasons.add("PostgreSQL objects still reference the discovered role")
    return sorted(reasons)


def terminal_label(value):
    return value.encode("unicode_escape").decode("ascii") if isinstance(value, str) else "?"


def describe_key(key):
    grant, generation, operation, scope = (terminal_label(key.get(field)) for field in KEY_FIELDS)
    return f"{grant}/{generation}, {operation} in {scope}"


def render_text(result):
    lines = [
        f'Discovery coverage: {result["discovery_coverage"]}',
        f'Retirement: {result["retirement"]}',
    ]
    if result["retirement"] == "sampled-closure-in-declared-scope":
        lines.append("  Declared paths and residual inventory were checked in separate samples.")
    for reason in result["retirement_blockers"]:
        lines.append(f"  Unresolved: {reason}")
    for heading, records in (("Root declarations", result["roots"]),
                             ("Dependent declarations", result["dependents"])):
        lines.extend(["", f"{heading} ({len(records)})"])
        for record in records:
            lines.append(f'  {describe_key(record)} — {record["effective"]} ({record["basis"]})')
            if record["witness_gate"] is not None:
                lines.append(f'    Sampled witness gate: {terminal_label(record["witness_gate"])}')
            if record["unresolved_gates"]:
                gates = ", ".join(terminal_label(gate) for gate in record["unresolved_gates"])
                lines.append(f"    Unresolved gates: {gates}")
            inventory = record["inventory"]
            if inventory["coverage"] != "not-configured":
                backend = "PostgreSQL" if inventory["backend"] == "postgresql" else "Redis"
                database = f' in {terminal_label(inventory["database"])}' if "database" in inventory else ""
                lines.append(f'    {backend} inventory: {inventory["coverage"]} for '
                             f'{terminal_label(inventory["role"])}{database}')
                if "sessions" in inventory:
                    lines.append(f'    Role sessions: {len(inventory["sessions"])} (generation unassigned)')
                    for session in inventory["sessions"]:
                        if "pid" in session:
                            lines.append(f'      PID {session["pid"]}, {terminal_label(session["started_at"])}, '
                                         f'{session["relative_to_rotation"]}')
                        else:
                            lines.append(f'      Redis client {session["id"]}, age {session["age_seconds"]}s')
                    members = ", ".join(terminal_label(member) for member in inventory["members"])
                    if backend == "PostgreSQL":
                        lines.append(f'    Direct member roles: {members or "none observed"}')
                        for role in inventory.get("role_access") or []:
                            lines.append(f'    Member {terminal_label(role["role"])}: '
                                         f'inherits={role["inherits"]}, SET ROLE={role["can_set_role"]}')
                        for dep in inventory.get("objects") or []:
                            lines.append(f'    PostgreSQL {dep["kind"]} dependency: {terminal_label(dep["object"])}')
            rotation = inventory.get("rotation_at")
            if rotation is not None:
                utc = datetime.fromtimestamp(rotation, timezone.utc).isoformat()
                lines.append(f"    Recorded rotation: {utc}")
            for event in inventory.get("lifecycle", []):
                utc = datetime.fromtimestamp(event["at"], timezone.utc).isoformat()
                lines.append(f'    Vault audit response: {event["kind"]} at {utc}')
            for obligation in record["obligations"]:
                if obligation["state"] == "pending":
                    lines.append(f'    Pending obligation: {terminal_label(obligation["name"])}')
    unresolved = result["unresolved_links"]
    lines.extend(["", f"Unresolved links ({len(unresolved)})"])
    for entry in unresolved:
        origin, link = entry["declaration"], entry["link"]
        lines.append(f'  {describe_key(origin)} {link["relation"]} {describe_key(link)}')
    return "\n".join(lines) + "\n"
