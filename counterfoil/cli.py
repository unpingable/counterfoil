# SPDX-License-Identifier: Apache-2.0
"""Counterfoil evidence-scoped authority reconciliation."""

import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

from .core import KEY_FIELDS, Ledger
from .impact import impact, render_text
from .metrics import render
from .retirement import render_retirement, retirement, tracked_grants
from .service import binding, dispatch, exclusive, observe, plan, recover, require_admission, status, verify


def read(path):
    return json.loads(Path(path).read_text())


def run_cycle(db, config, *, probes, auto):
    result = {"recovered": recover(db), "assessments": [], "actions": []}
    for key in db.keys():
        revision, spec = db.intent(key)
        all_events = [event for record in db.revisions(key) for event in db.events(record["revision"])]
        for event in all_events:
            if event["kind"] != "requested":
                continue
            action = event["action"]
            last = db.events(action=action)[-1]["kind"]
            if last in {"accepted", "unresolved"}:
                result["actions"].append({"action": action, "status": verify(db, config, action)})
        observe(db, revision, spec, config, probes=probes)
        assessment = status(db, revision, spec)
        policy = config.get("correction", {})
        if auto and spec["intended"] == "retired":
            for rule in policy.get("allow", []):
                gate = rule["binding"]["gate"]
                if (gate not in spec["gates"] or rule["kind"] != "terminate-session"
                        or rule["binding"] != binding(spec, gate)
                        or assessment["gates"][gate]["state"] is not True):
                    continue
                previous = [e for e in db.events(revision) if e["kind"] == "requested"
                            and e["data"]["binding"] == rule["binding"]]
                if previous:
                    continue  # One machine dispatch per declared revision and target.
                try:
                    require_admission(policy)
                    action = plan(db, revision, spec, gate)
                except ValueError as error:
                    result["actions"].append({"gate": gate, "status": "not-requested", "reason": str(error)})
                    continue
                result["actions"].append({"action": action, "status": dispatch(db, config, action)})
        result["assessments"].append(status(db, revision, spec))
    result["retirements"] = [retirement(db, grant, generation, update=True)
                             for grant, generation in sorted(tracked_grants(db))]
    return result


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--config", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("register").add_argument("declaration", type=Path)
    for name in ("show", "observe", "history", "plan", "obligation"):
        sub = commands.add_parser(name)
        for k in KEY_FIELDS:
            sub.add_argument(k)
        if name == "observe":
            sub.add_argument("--probe", action="store_true")
        elif name == "plan":
            sub.add_argument("gate")
        elif name == "obligation":
            sub.add_argument("name")
    for name in ("apply", "verify", "action"):
        commands.add_parser(name).add_argument("action")
    commands.add_parser("recover")
    commands.add_parser("metrics")
    impact_command = commands.add_parser("impact")
    impact_command.add_argument("grant_generation", metavar="GRANT/GENERATION")
    impact_command.add_argument("--format", choices=("json", "text"), default="json",
                                help="choose structured JSON or an operator summary")
    retirement_command = commands.add_parser("retirement", help="start or inspect a retirement watch")
    retirement_command.add_argument("grant_generation", metavar="GRANT/GENERATION")
    retirement_command.add_argument("--start", action="store_true")
    retirement_command.add_argument("--format", choices=("json", "text"), default="json")
    cycle = commands.add_parser("run")
    cycle.add_argument("--interval", type=float, default=0)
    cycle.add_argument("--probe", action="store_true")
    cycle.add_argument("--auto", action="store_true")
    args = parser.parse_args()
    if args.command == "run" and not 0 <= args.interval <= 86400:
        parser.error("interval must be between 0 and 86400 seconds")
    try:
        config = read(args.config) if args.config else {}
        while True:
            with exclusive(args.db), Ledger(args.db) as db:
                result = execute(db, config, args)
            if isinstance(result, str):
                print(result, end="", flush=True)
            else:
                print(json.dumps(result, sort_keys=True), flush=True)
            if args.command != "run" or args.interval == 0:
                return 0
            time.sleep(args.interval)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
        # Worker diagnostics and secret-bearing configuration are never included here.
        if isinstance(error, ValueError) and type(error) is ValueError:
            print(f"{parser.prog}: {error}", file=sys.stderr)
        else:
            print(f"{parser.prog}: {type(error).__name__}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


def execute(db, config, args):
    command = args.command
    if command == "register":
        return {"revision": db.register(read(args.declaration))}
    if command in {"impact", "retirement"}:
        grant, separator, generation = args.grant_generation.rpartition("/")
        if not separator or not grant or not generation:
            raise ValueError(f"{command} requires GRANT/GENERATION")
        if command == "retirement":
            result = retirement(db, grant, generation, start=args.start)
            return render_retirement(result) if args.format == "text" else result
        result = impact(db, grant, generation)
        return render_text(result) if args.format == "text" else result
    if command == "metrics":
        return render([status(db, *db.intent(key)) for key in db.keys()], time.time())
    if command == "recover":
        return {"recovered": recover(db)}
    if command == "run":
        return run_cycle(db, config, probes=args.probe, auto=args.auto)
    if command == "apply":
        return {"action": args.action, "status": dispatch(db, config, args.action)}
    if command == "verify":
        return {"action": args.action, "status": verify(db, config, args.action)}
    if command == "action":
        return db.events(action=args.action)
    key = {field: getattr(args, field) for field in KEY_FIELDS}
    revision, spec = db.intent(key)
    if command == "show":
        return status(db, revision, spec)
    if command == "history":
        return {"revisions": [{**item, "events": db.events(item["revision"])} for item in db.revisions(key)]}
    if command == "observe":
        observe(db, revision, spec, config, probes=args.probe)
        return status(db, revision, spec)
    if command == "plan":
        return {"action": plan(db, revision, spec, args.gate)}
    if command == "obligation":
        event = db.record(revision, "obligation", {"name": args.name, "state": "pending"})
        return {"event": event, "state": "pending"}
    raise RuntimeError("unhandled command")


if __name__ == "__main__":
    raise SystemExit(main())
