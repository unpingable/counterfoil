"""Operator workflow, external worker transport, and action recovery."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import subprocess
import time
import uuid

from .core import TERMINAL, assess, encoded, gate_evidence, joint_binding, key_of, obligations, require
from .discovery import inventory_binding, valid_inventory


@contextmanager
def exclusive(database):
    # Released by the kernel on process exit, including a killed dispatcher.
    fd = os.open(str(database) + ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def invoke(command, message):
    output = subprocess.run(command, input=json.dumps(message), capture_output=True, text=True,
                            timeout=12, check=True)
    reply = json.loads(output.stdout)
    if not isinstance(reply, dict):
        raise ValueError("invalid worker reply")
    return reply


def binding(spec, gate):
    rule = spec["gates"][gate]
    return dict(key_of(spec), gate=gate, instance=rule["instance"], target=rule.get("target", {}))


def observe(db, revision, spec, config, *, probes=False, only=None):
    reports = []
    for gate, rule in spec["gates"].items():
        if only is not None and gate != only:
            continue
        request = binding(spec, gate)
        for source in rule["sources"]:
            command = config.get("sources", {}).get(source)
            started = time.time()
            report = dict(request, source=source, subject=spec["subject"], observed_at=started, state=None)
            if command is None or command.get("probe", False) and not probes:
                report["error"] = "source-not-enabled"
                db.record(revision, "observation", report)
                reports.append(report)
                continue
            try:
                reply = invoke(command["argv"], dict(request, mode="probe" if command.get("probe") else "observe"))
                if reply.get("source") != source or reply.get("binding") != request:
                    report["error"] = "worker-binding-mismatch"
                elif type(reply.get("state")) is bool:
                    report["state"] = reply["state"]
                    report["measurement"] = reply.get("measurement")
                    if "valid_until" in reply:
                        report["valid_until"] = reply["valid_until"]
                    report["instance"] = reply.get("actual_instance")
                else:
                    report["error"] = "observation-unavailable"
                    report["instance"] = reply.get("actual_instance")
            except (ValueError, OSError, subprocess.SubprocessError):
                report["error"] = "observation-unavailable"
            db.record(revision, "observation", report)
            reports.append(report)
    if only is None:
        if "joint_source" in spec:
            observe_joint(db, revision, spec, config)
        for source in spec.get("rotation_sources", []):
            command = config.get("sources", {}).get(source)
            if not command or command.get("probe"):
                continue
            result = dict(key_of(spec), source=source, sampled_at=time.time(), recorded=False)
            try:
                reply = invoke(command["argv"], dict(key_of(spec), mode="rotation"))
                if reply.get("source") == source and reply.get("authority_key") == key_of(spec):
                    result["recorded"] = reply.get("recorded") is True
                    if result["recorded"]:
                        result.update(event_time=reply["event_time"], instance=reply["actual_instance"],
                                      event=reply.get("event", "rotation"))
            except (KeyError, ValueError, OSError, subprocess.SubprocessError):
                pass
            db.record(revision, "rotation-metadata", result)
        if "inventory" in spec:
            observe_inventory(db, revision, spec, config)
    return reports


def observe_inventory(db, revision, spec, config):
    source = spec["inventory"]["source"]
    request = inventory_binding(spec)
    command = config.get("sources", {}).get(source)
    sample = {"sampled_at": time.time(), "binding": request, "source": source}
    if command and not command.get("probe"):
        try:
            reply = invoke(command["argv"], {"mode": "inventory", "binding": request})
            if (reply.get("source") == source and reply.get("binding") == request
                    and reply.get("instance") == request["instance"]
                    and valid_inventory(reply, redis=spec["inventory"].get("kind") == "redis")):
                for field in ("sessions", "members", "truncated", "role_access", "objects"):
                    if field in reply:
                        sample[field] = reply[field]
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    db.record(revision, "inventory", sample)


def observe_joint(db, revision, spec, config):
    source = spec["joint_source"]["source"]
    request = joint_binding(spec)
    record = {"source": source, "binding": request, "instance": None, "error": "observation-unavailable"}
    command = config.get("sources", {}).get(source)
    if command and not command.get("probe"):
        try:
            reply = invoke(command["argv"], {"mode": "joint", "binding": request})
            encoded(reply)  # Reject non-JSON numeric values before writing to the ledger.
            if reply.get("source") == source and reply.get("binding") == request:
                record["instance"] = reply.get("actual_instance")
                record.pop("error")
                for field in ("sequence", "captured_at", "states"):
                    record[field] = reply.get(field)
        except (ValueError, OSError, subprocess.SubprocessError):
            pass
    record["observed_at"] = time.time()
    db.record(revision, "joint-observation", record)


def status(db, revision, spec):
    events = db.events(revision)
    revisions = db.revisions(spec)
    history = [event for record in revisions
               for event in (events if record["revision"] == revision else db.events(record["revision"]))]
    result = assess(spec, [event["data"] for event in events if event["kind"] == "observation"],
                    joint=[event["data"] for event in events if event["kind"] == "joint-observation"],
                    prior_joint=[event["data"] for event in history
                                 if event["kind"] == "joint-observation" and event["revision"] != revision],
                    declared_at=next(record["declared_at"] for record in revisions
                                     if record["revision"] == revision))
    result.update(schema="authority.assessment.v1", revision=revision, subject=spec["subject"],
                  obligations=obligations(history))
    intended, effective, legitimacy = spec["intended"], result["effective"], result["legitimacy"]
    if ((intended, effective) in {("retired", "exercisable"), ("active", "closed")}
            or (legitimacy == "invalid" and effective == "exercisable")):
        result["attention"] = "divergence"
    elif effective == "unresolved" or spec.get("issuer_gate") and legitimacy == "unresolved":
        result["attention"] = "unresolved"
    elif intended == "unresolved":
        result["attention"] = "review"
    else:
        result["attention"] = "none"
    return result


def recover(db):
    recovered = []
    for action, revision in db.pending_dispatches():
        db.record(revision, "unresolved", {"reason": "interrupted-after-dispatch", "verify_only": True}, action)
        recovered.append(action)
    return recovered


def plan(db, revision, spec, gate):
    require(spec["intended"] == "retired", "correction requires retired intent")
    require(spec["gates"][gate].get("correction") == "terminate-session", "no supported correction for gate")
    reports = [e["data"] for e in db.events(revision) if e["kind"] == "observation"]
    require(native_session_evidence(spec, gate, reports)["state"] is True,
            "fresh independent evidence of a surviving PostgreSQL target is required")
    requested = binding(spec, gate)
    target = {field: value for field, value in requested["target"].items() if field != "epoch"}
    for key in db.keys():
        for old in db.revisions(key):
            for event in db.events(old["revision"]):
                if event["kind"] != "requested":
                    continue
                prior = event["data"]["binding"]
                prior_target = {field: value for field, value in prior["target"].items() if field != "epoch"}
                if prior["instance"] != requested["instance"] or prior_target != target:
                    continue
                latest = db.events(action=event["action"])[-1]["kind"]
                require(latest in {"failed", "cancelled"}, "target already has an action; verify it first")
    action = str(uuid.uuid4())
    db.record(revision, "requested", {"kind": "terminate-session", "binding": binding(spec, gate)}, action)
    return action


def correction_events(db, action):
    events = db.events(action=action)
    require(events and events[0]["kind"] == "requested", "unknown action")
    return events


def require_admission(policy):
    if "admission_file" not in policy:
        return
    try:
        admission = json.loads(Path(policy["admission_file"]).read_text())
    except (OSError, TypeError, ValueError):
        admission = None
    require(admission == {"admitted": True} and admission["admitted"] is True,
            "correction held: independent recovery admission missing")


def authorize(config, request):
    policy = config.get("correction")
    allowed = policy and any(
        rule == {"kind": request["kind"], "binding": request["binding"]}
        for rule in policy.get("allow", [])
    )
    require(allowed, "independent correction authorization missing")
    require_admission(policy)
    return policy


def native_session_evidence(spec, gate, reports, corrector=None):
    independent = [report for report in reports if report.get("source") != corrector]
    return gate_evidence(spec, gate, independent, time.time(), measurement="pg-session")


def dispatch(db, config, action):
    events = correction_events(db, action)
    proposal = events[0]
    request = proposal["data"]
    policy = authorize(config, request)
    require(events[-1]["kind"] == "requested", "action already dispatched or resolved")
    revision, spec = db.intent(request["binding"])
    require(revision == proposal["revision"], "declaration changed after proposal")
    gate = request["binding"]["gate"]
    reports = observe(db, revision, spec, config, only=gate)
    state = native_session_evidence(spec, gate, reports, policy["source"])["state"]
    if state is not True:
        db.record(revision, "cancelled", {"reason": "fresh-preflight-did-not-confirm-target"}, action)
        return "cancelled"

    require_admission(policy)
    db.record(revision, "dispatching", {"request_id": action, "source": policy["source"]}, action)
    try:
        reply = invoke(policy["argv"], dict(request["binding"], mode="correct", request_id=action))
    except (ValueError, OSError, subprocess.SubprocessError):
        reply = {}
    if (reply.get("request_id") == action and reply.get("binding") == request["binding"]
            and reply.get("source") == policy["source"]):
        if reply.get("status") == "accepted":
            db.record(revision, "accepted", {"request_id": action}, action)
            return verify(db, config, action)
        if reply.get("status") == "rejected":
            db.record(revision, "failed", {"reason": "worker-precondition-rejected"}, action)
            return "failed"
    db.record(revision, "unresolved", {"reason": "correction-outcome-unknown", "verify_only": True}, action)
    return "unresolved"


def verify(db, config, action):
    events = correction_events(db, action)
    last = events[-1]["kind"]
    if last in TERMINAL:
        return last
    require(last in {"accepted", "unresolved"}, "action has no dispatched effect to verify")
    first = events[0]
    request = first["data"]["binding"]
    revision = first["revision"]
    spec = next(item["declaration"] for item in db.revisions(request) if item["revision"] == revision)
    gate = request["gate"]
    reports = observe(db, revision, spec, config, only=gate)
    corrector = next((event["data"].get("source") for event in events if event["kind"] == "dispatching"), None)
    evidence = native_session_evidence(spec, gate, reports, corrector)
    if evidence["state"] is False:
        result = "observed-effective"
        data = {"effect": "tracked-session-absent", "evidence": evidence, "attribution": "unestablished"}
    else:
        result = "unresolved"
        data = {"reason": "fresh-effect-not-established", "evidence": evidence, "verify_only": True}
    db.record(revision, result, data, action)
    return result
