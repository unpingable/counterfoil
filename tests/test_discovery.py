import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from reconciler.core import Ledger
from reconciler.discovery import inventory_binding
from reconciler.impact import impact, render_text
from reconciler.service import observe_inventory
from test_core import report, spec


class DiscoveryTest(unittest.TestCase):
    def test_rotation_retirement_and_unavailable_inventory(self):
        item = dict(spec(), dependencies=[], inventory={
            "source": "inventory", "instance": "pg/1", "role": "reader", "database": "postgres", "max_age": 10,
        })
        config = {"sources": {"inventory": {"argv": ["inventory"]}}}
        reply = {"source": "inventory", "binding": inventory_binding(item), "instance": "pg/1",
                 "sessions": [{"pid": 123, "started_at": "1970-01-01T00:01:39Z"}],
                 "members": ["service"], "truncated": False}
        with tempfile.TemporaryDirectory() as folder, Ledger(Path(folder) / "state") as db:
            with patch("time.time", return_value=105):
                revision = db.register(item)
                db.record(revision, "observation", report())
                db.record(revision, "rotation-metadata", {"source": "audit", "recorded": True,
                                                        "event_time": "1970-01-01T00:01:40Z"})
                with patch("reconciler.service.invoke", return_value=reply):
                    observe_inventory(db, revision, item, config)
                open_report = impact(db, "g", "C0")
                self.assertEqual(open_report["retirement"], "unestablished")
                self.assertIn("predates-rotation", render_text(open_report))
                self.assertIn("Direct member roles: service", render_text(open_report))
                with patch("reconciler.service.invoke", return_value=dict(reply, sessions=[], members=[])):
                    observe_inventory(db, revision, item, config)
                self.assertEqual(impact(db, "g", "C0")["retirement"], "sampled-closure-in-declared-scope")
                with patch("reconciler.service.invoke", return_value=dict(reply, sessions=[], members=[],
                                                                           truncated=True)):
                    observe_inventory(db, revision, item, config)
                truncated = impact(db, "g", "C0")
                self.assertEqual(truncated["retirement"], "unestablished")
                self.assertEqual(truncated["roots"][0]["inventory"]["coverage"], "truncated")
                with patch("reconciler.service.invoke", return_value=dict(reply, sessions=[], members=[])):
                    observe_inventory(db, revision, item, config)
                db.record(revision, "obligation", {"name": "check downstream pool", "state": "pending"})
                self.assertEqual(impact(db, "g", "C0")["retirement"], "unestablished")
                with patch("reconciler.service.invoke", return_value=dict(reply, instance="wrong")):
                    observe_inventory(db, revision, item, config)
                self.assertEqual(impact(db, "g", "C0")["roots"][0]["inventory"]["coverage"], "unavailable")
            with patch("time.time", return_value=116):
                self.assertEqual(impact(db, "g", "C0")["roots"][0]["inventory"]["coverage"], "stale")
