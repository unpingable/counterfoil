import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from counterfoil.cli import run_cycle
from counterfoil.core import Ledger
from counterfoil.service import binding, dispatch, observe, plan, recover, status, verify
from test_core import report, spec


class ActionTest(unittest.TestCase):
    def test_lost_response_is_never_replayed(self):
        with tempfile.TemporaryDirectory() as folder:
            item = spec()
            item["gates"]["session"]["correction"] = "terminate-session"
            policy = {"sources": {"observer": {"argv": ["inspect"]}}, "correction": {
                "source": "fixer", "argv": ["correct"],
                "allow": [{"kind": "terminate-session", "binding": binding(item, "session")}],
            }}
            path = Path(folder) / "ledger"
            notice = binding(item, "session")
            with Ledger(path) as database, patch("counterfoil.service.time.time", return_value=105):
                revision = database.register(item)
                database.record(revision, "observation", report(state=True, measurement="pg-session"))
                action = plan(database, revision, item, "session")
                with self.assertRaises(ValueError):
                    dispatch(database, {"sources": {}}, action)

                database.record(revision, "dispatching", {"request_id": action}, action)
            with Ledger(path) as database:
                self.assertEqual(recover(database), [action])
                with self.assertRaises(ValueError):
                    dispatch(database, policy, action)
                reply = {"source": "observer", "binding": notice, "state": False, "actual_instance": "pg/1", "measurement": "pg-session"}
                with patch("counterfoil.service.invoke", return_value=reply) as worker:
                    self.assertEqual(verify(database, policy, action), "observed-effective")
                    self.assertEqual(worker.call_args.args[0], ["inspect"])
                self.assertEqual(database.events(action=action)[-1]["data"]["attribution"], "unestablished")

    def test_missing_preflight_observer_does_not_reuse_fresh_looking_history(self):
        with tempfile.TemporaryDirectory() as folder:
            item = spec()
            item["gates"]["session"]["correction"] = "terminate-session"
            config = {"correction": {
                "source": "fixer", "argv": ["correct"],
                "allow": [{"kind": "terminate-session", "binding": binding(item, "session")}],
            }}
            with Ledger(Path(folder) / "ledger") as database, patch(
                "counterfoil.service.time.time", return_value=105
            ):
                revision = database.register(item)
                database.record(revision, "observation", report(state=True, measurement="pg-session"))
                action = plan(database, revision, item, "session")
                with patch("counterfoil.service.invoke") as worker:
                    self.assertEqual(dispatch(database, config, action), "cancelled")
                    worker.assert_not_called()


class ObservationTest(unittest.TestCase):
    def test_removed_source_supersedes_unexpired_evidence(self):
        item = spec()
        with tempfile.TemporaryDirectory() as folder, Ledger(Path(folder) / "state") as db:
            revision = db.register(item)
            db.record(revision, "observation", report(state=True))
            with patch("counterfoil.service.time.time", return_value=105):
                self.assertEqual(status(db, revision, item)["effective"], "exercisable")
                observe(db, revision, item, {})
                result = status(db, revision, item)
        self.assertEqual(result["effective"], "unresolved")
        self.assertEqual(result["gates"]["session"]["sources"]["observer"], "unavailable")

    def test_unavailable_observation_invalidates_native_planning_evidence(self):
        item = spec()
        item["gates"]["session"]["correction"] = "terminate-session"
        with tempfile.TemporaryDirectory() as folder, Ledger(Path(folder) / "state") as db:
            revision = db.register(item)
            db.record(revision, "observation", report(state=True, measurement="pg-session"))
            db.record(revision, "observation", report(state=None, observed_at=103))
            with patch("counterfoil.service.time.time", return_value=105):
                with self.assertRaisesRegex(ValueError, "fresh independent evidence"):
                    plan(db, revision, item, "session")

    def test_missing_or_held_external_admission_blocks_dispatch(self):
        item = spec()
        item["gates"]["session"]["correction"] = "terminate-session"
        with tempfile.TemporaryDirectory() as folder, Ledger(Path(folder) / "state") as db:
            revision = db.register(item)
            db.record(revision, "observation", report(state=True, measurement="pg-session"))
            permit = Path(folder) / "permit.json"
            config = {"correction": {"admission_file": str(permit), "source": "corrector", "argv": [],
                                     "allow": [{"kind": "terminate-session", "binding": binding(item, "session")}]}}
            with patch("counterfoil.service.time.time", return_value=105):
                action = plan(db, revision, item, "session")
                with patch("counterfoil.service.invoke") as worker:
                    for body in (None, '{"admitted": false}', '{"admitted": 1}', "invalid"):
                        if body is not None:
                            permit.write_text(body)
                        with self.assertRaisesRegex(ValueError, "correction held"):
                            dispatch(db, config, action)
                    worker.assert_not_called()
                    self.assertEqual(db.events(action=action)[-1]["kind"], "requested")

    def test_automatic_cycle_reports_hold_without_planning(self):
        item = spec()
        item["gates"]["session"]["correction"] = "terminate-session"
        with tempfile.TemporaryDirectory() as folder, Ledger(Path(folder) / "state") as db:
            revision = db.register(item)
            db.record(revision, "observation", report(state=True, measurement="pg-session"))
            config = {"correction": {"admission_file": str(Path(folder) / "missing"),
                                     "source": "corrector", "argv": [],
                                     "allow": [{"kind": "terminate-session", "binding": binding(item, "session")}]}}
            with (patch("counterfoil.cli.observe"), patch("counterfoil.cli.plan") as planner,
                  patch("counterfoil.service.time.time", return_value=105)):
                cycle = run_cycle(db, config, probes=False, auto=True)
            planner.assert_not_called()
            self.assertEqual(cycle["actions"][0]["status"], "not-requested")
            self.assertIn("correction held", cycle["actions"][0]["reason"])
            self.assertEqual(cycle["assessments"][0]["effective"], "exercisable")
