"""Read-only impact analysis over exact, declared authority relationships."""

from collections import defaultdict, deque

from .core import KEY_FIELDS, require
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
            basis=assessment["basis"], obligations=assessment["obligations"],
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
    return {
        "schema": "authority.impact.v1",
        "roots": [records[key] for key in sorted(roots)],
        "dependents": [records[key] for key in sorted(reached - roots)],
        "unresolved_links": unresolved,
        "discovery_coverage": "partial",
        "retirement": "unestablished",
    }
