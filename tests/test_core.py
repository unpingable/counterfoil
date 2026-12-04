import tempfile
import unittest
from pathlib import Path

from counterfoil.core import Ledger, assess

KEY = {"grant": "g", "generation": "C0", "operation": "write", "scope": "test"}
TARGET = dict(KEY, gate="session", instance="pg/1")


def spec():
    return dict(KEY, intended="retired", subject="app", paths=[["session"]],
                coverage={"complete": True, "envelope": "fixture entrypoint"},
                gates={"session": {"instance": "pg/1", "sources": ["observer", "peer"], "max_age": 10}},
                dependencies=[{"relation": "derived-from", "grant": "root"}])


def report(**changes):
    return dict(dict(TARGET, source="observer", observed_at=100, state=False), **changes)


class EvidenceTest(unittest.TestCase):
    def test_closed_only_with_fresh_bound_evidence(self):
        self.assertEqual(assess(spec(), [report()], 105)["effective"], "closed")
        for changed in ({"observed_at": 80}, {"generation": "C1"}, {"instance": "pg/2"}, {"scope": "other"}):
            self.assertEqual(assess(spec(), [report(**changed)], 105)["effective"], "unresolved")

    def test_conflict_and_partial_positive(self):
        self.assertEqual(assess(spec(), [report(), report(source="peer", state=True)], 105)["effective"], "unresolved")
        item = spec()
        item["coverage"]["complete"] = False
        self.assertEqual(assess(item, [report()], 105)["effective"], "unresolved")
        self.assertEqual(assess(item, [report(state=True)], 105)["effective"], "exercisable")
        item["coverage"]["common_fence"] = "session"
        self.assertEqual(assess(item, [report()], 105)["effective"], "closed")

    def test_paths_compose_over_same_observations(self):
        item = spec()
        item["gates"]["other"] = item["gates"]["session"]
        item["paths"] = [["session"], ["other"]]
        self.assertEqual(assess(item, [report()], 105)["effective"], "unresolved")
        item["paths"] = [["session", "other"]]
        self.assertEqual(assess(item, [report()], 105)["effective"], "closed")

    def test_alternative_paths_can_stay_open_between_blocked_samples(self):
        item = spec()
        item["gates"]["other"] = item["gates"]["session"]
        item["paths"] = [["session"], ["other"]]
        timeline = [(False, True), (True, True), (True, False)]
        self.assertTrue(all(any(states) for states in timeline))
        observed = [report(state=timeline[0][0]),
                    report(gate="other", observed_at=103, state=timeline[-1][1])]
        result = assess(item, observed, 105)
        self.assertEqual(result["effective"], "unresolved")
        self.assertEqual(result["basis"], "joint-validity-unestablished")

    def test_required_gates_can_open_without_ever_opening_together(self):
        item = spec()
        item["gates"]["other"] = item["gates"]["session"]
        item["paths"] = [["session", "other"]]
        timeline = [(True, False), (False, False), (False, True)]
        self.assertFalse(any(all(states) for states in timeline))
        observed = [report(state=timeline[0][0]),
                    report(gate="other", observed_at=103, state=timeline[-1][1])]
        result = assess(item, observed, 105)
        self.assertEqual(result["effective"], "unresolved")
        self.assertEqual(result["basis"], "joint-validity-unestablished")

    def test_one_sampled_blocker_can_cover_every_declared_path(self):
        item = spec()
        item["gates"]["other"] = item["gates"]["session"]
        item["paths"] = [["session"], ["session", "other"]]
        result = assess(item, [report()], 105)
        self.assertEqual(result["effective"], "closed")
        self.assertEqual(result["witness_gate"], "session")

    def test_reordered_reports_cannot_resurrect_invalidated_source(self):
        older = report(state=True, observed_at=100)
        unavailable = report(state=None, observed_at=103)
        result = assess(spec(), [unavailable, older], 105)
        self.assertEqual(result["effective"], "unresolved")
        self.assertEqual(result["gates"]["session"]["sources"]["observer"], "unavailable")

    def test_conflicting_same_source_timestamp_is_order_independent(self):
        opened = report(state=True)
        blocked = report()
        for samples in ([opened, blocked], [blocked, opened]):
            result = assess(spec(), samples, 105)
            self.assertEqual(result["effective"], "unresolved")
            self.assertEqual(result["gates"]["session"]["sources"]["observer"],
                             "conflicting-same-time")
        self.assertEqual(assess(spec(), [opened, opened], 105)["effective"], "exercisable")
        self.assertEqual(assess(spec(), [opened, blocked, report(observed_at=103)], 105)["effective"],
                         "closed")

    def test_history_and_intent_survive_reopen(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.db"
            with Ledger(path) as db:
                revision = db.register(spec())
                db.record(revision, "observation", report())
            with Ledger(path) as db:
                self.assertEqual(db.intent(KEY)[0], revision)
                self.assertEqual(db.events(revision)[0]["data"], report())

    def test_issuer_expiry_does_not_erase_effective_path(self):
        item = spec()
        item["issuer_gate"] = "issuer"
        item["gates"]["issuer"] = item["gates"]["session"]
        observed = [report(state=True), report(gate="issuer", valid_until=102)]
        self.assertEqual(assess(item, observed, 101)["legitimacy"], "invalid")
        result = assess(item, observed, 105)
        self.assertEqual(result["effective"], "exercisable")
        self.assertEqual(result["legitimacy"], "unresolved")
