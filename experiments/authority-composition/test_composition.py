import unittest
from composition import assess, PATHS


class CompositionTest(unittest.TestCase):
    def test_same_evidence_depends_on_path_topology(self):
        observed = {"credential": False, "file": None, "sink": True}
        self.assertEqual(assess(PATHS["either"], observed), "unresolved")
        self.assertEqual(assess(PATHS["both"], observed), "closed")

    def test_common_fence_dominates_missing_upstream_evidence(self):
        self.assertEqual(assess(PATHS["either"], {"sink": False}), "closed")

    def test_shared_sink_missing_prevents_positive_conclusion(self):
        self.assertEqual(assess(PATHS["either"], {"credential": True}), "unresolved")

    def test_proven_live_path_is_sufficient(self):
        self.assertEqual(
            assess(PATHS["either"], {"credential": True, "sink": True}), "exercisable"
        )
