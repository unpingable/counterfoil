import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reconciler.core import Ledger
from reconciler.service import binding, dispatch, plan, recover, verify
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
            with Ledger(path) as database, patch("reconciler.service.time.time", return_value=105):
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
                with patch("reconciler.service.invoke", return_value=reply) as worker:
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
                "reconciler.service.time.time", return_value=105
            ):
                revision = database.register(item)
                database.record(revision, "observation", report(state=True, measurement="pg-session"))
                action = plan(database, revision, item, "session")
                with patch("reconciler.service.invoke") as worker:
                    self.assertEqual(dispatch(database, config, action), "cancelled")
                    worker.assert_not_called()
