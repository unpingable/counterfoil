import unittest

from counterfoil.metrics import render


class ProjectionTest(unittest.TestCase):
    def test_divergence_and_unresolved_are_distinct(self):
        root = dict(grant="root", generation="C0", operation="read", scope="test")
        divergence = dict(root, effective="closed", legitimacy="current", attention="divergence")
        unknown = dict(root, generation="C1", effective="unresolved", legitimacy="unresolved",
                       attention="unresolved")
        metrics = render([divergence, unknown], 100)
        self.assertIn(
            'authority_reconciler_attention_state{grant="root",generation="C0",operation="read",'
            'scope="test",state="divergence"} 1\n', metrics)
        self.assertIn(
            'authority_reconciler_attention_state{grant="root",generation="C1",operation="read",'
            'scope="test",state="divergence"} 0\n', metrics)
        self.assertIn(
            'authority_reconciler_attention_state{grant="root",generation="C1",operation="read",'
            'scope="test",state="unresolved"} 1\n', metrics)
