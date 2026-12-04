import json
from pathlib import Path
import sys
import tempfile
import time
import unittest

from counterfoil.core import Ledger, assess, joint_binding, validate_spec
from counterfoil.service import observe, status
from test_core import report, spec


def declaration(paths=None):
    item = spec()
    item["gates"]["other"] = dict(item["gates"]["session"], instance="other/1")
    item["paths"] = paths or [["session"], ["other"]]
    item["joint_source"] = {"source": "coordinator", "instance": "control/1", "max_age": 10}
    return validate_spec(item)


def observation(item, **changes):
    return dict({"source": "coordinator", "binding": joint_binding(item), "observed_at": 104,
                 "instance": "control/1", "captured_at": 103, "sequence": 1,
                 "states": {"session": False, "other": False}}, **changes)


class JointTest(unittest.TestCase):
    def test_joint_capture_establishes_both_composition_polarities(self):
        item = declaration()
        result = assess(item, [], 105, joint=[observation(item)])
        self.assertEqual(result["effective"], "closed")
        self.assertEqual(result["basis"], "joint-observation")
        self.assertEqual(result["joint"]["captured_at"], 103)
        item = declaration([["session", "other"]])
        signal = observation(item, states={"session": True, "other": True})
        self.assertEqual(assess(item, [], 105, joint=[signal])["effective"], "exercisable")

    def test_transition_or_rollback_invalidates_a_still_fresh_capture(self):
        item = declaration()
        prior = observation(item)
        invalidated = observation(item, sequence=2, observed_at=105, captured_at=105, states=None)
        replay = observation(item, observed_at=106)
        self.assertEqual(assess(item, [], 107, joint=[prior, invalidated])["effective"], "unresolved")
        result = assess(item, [], 107, joint=[replay, invalidated, prior])
        self.assertEqual(result["effective"], "unresolved")
        self.assertEqual(result["joint"]["reason"], "sequence-regressed")

    def test_wrong_binding_expiry_and_later_contradiction(self):
        item = declaration()
        bad = [observation(item, binding=joint_binding(declaration([["session", "other"]]))),
               observation(item, instance="restored/2"),
               observation(item, captured_at=94),
               observation(item, states={"session": False})]
        for signal in bad:
            self.assertEqual(assess(item, [], 105, joint=[signal])["effective"], "unresolved")
        result = assess(item, [report(state=True, observed_at=105)], 106, joint=[observation(item)])
        self.assertEqual(result["effective"], "exercisable")
        self.assertEqual(result["joint"]["reason"], "superseded-by-gate-evidence")

    def test_intervening_gate_transition_cannot_be_erased_by_later_agreement(self):
        item = declaration()
        transition = report(state=True, observed_at=104)
        restored = report(state=False, observed_at=106)
        result = assess(item, [transition, restored], 107, joint=[observation(item)])
        self.assertEqual(result["effective"], "unresolved")
        self.assertEqual(result["joint"]["reason"], "superseded-by-gate-evidence")

    def test_real_worker_observation_records_surviving_invalidation(self):
        item = declaration()
        request = joint_binding(item)
        with tempfile.TemporaryDirectory() as folder, Ledger(Path(folder) / "state") as db:
            worker = Path(folder) / "worker.json"
            capture = Path(folder) / "capture.json"
            worker.write_text(json.dumps({"mode": "joint", "kind": "file-joint", "source": "coordinator",
                                          "allow": [request], "backend": {"file": str(capture)}}))
            config = {"sources": {"coordinator": {"argv": [sys.executable, "-m", "counterfoil.worker",
                                                           str(worker)]}}}
            revision = db.register(item)
            original = {"binding": request, "instance": "control/1", "sequence": 1,
                        "captured_at": time.time(), "states": {"session": False, "other": False}}
            capture.write_text(json.dumps(original))
            observe(db, revision, item, config)
            self.assertEqual(status(db, revision, item)["effective"], "closed")
            copy = Path(folder) / "restored-state"
            with Ledger(copy) as stale:
                db.connection.backup(stale.connection)

            capture.write_text(json.dumps(dict(original, sequence=2, captured_at=time.time(), states=None)))
            observe(db, revision, item, config)
            result = status(db, revision, item)
            self.assertEqual(result["effective"], "unresolved")
            self.assertEqual(result["joint"]["reason"], "invalidated")

            with Ledger(copy) as stale:
                self.assertEqual(status(stale, revision, item)["effective"], "closed")
                observe(stale, revision, item, config)
                self.assertEqual(status(stale, revision, item)["joint"]["reason"], "invalidated")

            revision = db.register(item)
            self.assertEqual(status(db, revision, item)["joint"]["reason"], "missing")
            capture.write_text(json.dumps(original))
            observe(db, revision, item, config)
            self.assertEqual(status(db, revision, item)["joint"]["reason"], "sequence-regressed")

            capture.write_text(json.dumps(dict(original, sequence=3, captured_at=time.time())))
            observe(db, revision, item, config)
            self.assertEqual(status(db, revision, item)["effective"], "closed")
