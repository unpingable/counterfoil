import unittest
from restoration import reconcile, run


class RestorationTest(unittest.TestCase):
    def test_current_witness_and_effect_are_independent(self):
        self.assertEqual(reconcile(True, None), "unresolved")
        self.assertEqual(reconcile(True, False), "resurrected")
        self.assertEqual(reconcile(True, True), "legitimate-and-exercisable")
        self.assertEqual(reconcile(False, False), "invalid-and-contained")
        self.assertEqual(reconcile(False, True), "legitimate-but-blocked")

    def test_real_restoration_pair_and_recovery_controls(self):
        result = run()
        self.assertTrue(result["paired_equal_input"])
        self.assertTrue(result["paired_distinct_legitimacy"])
        self.assertTrue(result["supported"])
