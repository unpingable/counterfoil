from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from counterfoil.cli import run_cycle
from counterfoil.core import Ledger
from counterfoil.retirement import retirement
from test_core import report, spec


class RetirementTest(unittest.TestCase):
    def test_observation_loop_tracks_closure_and_later_loss_of_evidence(self):
        declaration = dict(spec(), dependencies=[], inventory={
            "source": "inventory", "instance": "pg/1", "role": "app", "database": "test", "max_age": 10,
        })
        with tempfile.TemporaryDirectory() as directory, Ledger(Path(directory) / "ledger") as db:
            revision = db.register(declaration)
            with patch("time.time", return_value=105), patch("counterfoil.cli.observe"):
                db.record(revision, "observation", report(state=True))
                initial = retirement(db, "g", "C0", start=True)
                self.assertEqual(initial["current"]["state"], "unestablished")
                db.record(revision, "observation", report(observed_at=104))
                db.record(revision, "inventory", {"sampled_at": 104, "sessions": [],
                                                  "members": [], "truncated": False, "role_access": [], "objects": []})
                result = run_cycle(db, {}, probes=False, auto=False)["retirements"][0]
                self.assertEqual(result["current"]["state"], "sampled-closure-in-declared-scope")
                run_cycle(db, {}, probes=False, auto=False)
                self.assertEqual(sum(e["kind"] == "retirement-transition" for e in db.events(revision)), 1)
            with patch("time.time", return_value=116), patch("counterfoil.cli.observe"):
                followup = run_cycle(db, {}, probes=False, auto=False)["retirements"][0]
                self.assertEqual(followup["current"]["state"], "unestablished")
                self.assertEqual(followup["baseline"], initial["baseline"])
                self.assertEqual(sum(e["kind"] == "retirement-transition" for e in db.events(revision)), 2)
