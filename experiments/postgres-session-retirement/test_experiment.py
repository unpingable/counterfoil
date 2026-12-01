import unittest

from experiment import evaluate, session_verdict


class SessionVerdictTest(unittest.TestCase):
    def test_missing_or_conflicting_observations_preserve_uncertainty(self):
        for present, usable in [(None, None), (True, None), (True, False), (False, True), (None, True)]:
            with self.subTest(present=present, usable=usable):
                evidence = {"backend_present": present, "same_connection_read": usable}
                self.assertEqual(session_verdict(evidence), "unresolved")
        self.assertEqual(session_verdict(None), "unresolved")

    def test_fresh_observations_can_resolve_session_status(self):
        self.assertEqual(session_verdict({"backend_present": True, "same_connection_read": True}), "present-and-usable")
        self.assertEqual(session_verdict({"backend_present": False, "same_connection_read": None}), "closed")
        self.assertEqual(session_verdict({"backend_present": False, "same_connection_read": False}), "closed")


class OutcomeTest(unittest.TestCase):
    def test_transport_failure_with_backend_still_present_is_inconclusive(self):
        restricted = {"rotation": "completed", "old_fresh_login": "password-rejected",
                      "new_fresh_login": "accepted", "session_evidence": None}
        a = {"restricted_input": restricted, "restricted_verdict": "unresolved",
             "checkpoint": {"same_connection_read": False, "backend_present": True}}
        b = {"restricted_input": restricted.copy(), "restricted_verdict": "unresolved",
             "checkpoint": {"same_connection_read": None, "backend_present": False}}
        self.assertEqual(evaluate(a, b), "inconclusive-session-read")
