import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from counterfoil.core import Ledger
from counterfoil.discovery import inventory_binding
from counterfoil.impact import impact, render_text
from counterfoil.service import observe_inventory
from test_core import report, spec


class DiscoveryTest(unittest.TestCase):
    def test_rotation_retirement_and_unavailable_inventory(self):
        item = dict(spec(), dependencies=[], inventory={
            "source": "inventory", "instance": "pg/1", "role": "reader", "database": "postgres", "max_age": 10,
        })
        config = {"sources": {"inventory": {"argv": ["inventory"]}}}
        reply = {"source": "inventory", "binding": inventory_binding(item), "instance": "pg/1",
                 "sessions": [{"pid": 123, "started_at": "1970-01-01T00:01:39Z"}],
                 "members": ["service"], "truncated": False, "role_access": [], "objects": []}
        with tempfile.TemporaryDirectory() as folder, Ledger(Path(folder) / "state") as db:
            with patch("time.time", return_value=105):
                revision = db.register(item)
                db.record(revision, "observation", report())
                db.record(revision, "rotation-metadata", {"source": "audit", "recorded": True,
                                                        "event_time": "1970-01-01T00:01:40Z"})
                with patch("counterfoil.service.invoke", return_value=reply):
                    observe_inventory(db, revision, item, config)
                open_report = impact(db, "g", "C0")
                self.assertEqual(open_report["retirement"], "unestablished")
                self.assertIn("predates-rotation", render_text(open_report))
                self.assertIn("Direct member roles: service", render_text(open_report))
                with patch("counterfoil.service.invoke", return_value=dict(reply, sessions=[], members=[])):
                    observe_inventory(db, revision, item, config)
                self.assertEqual(impact(db, "g", "C0")["retirement"], "sampled-closure-in-declared-scope")
                with patch("counterfoil.service.invoke", return_value=dict(reply, sessions=[], members=[],
                                                                           truncated=True)):
                    observe_inventory(db, revision, item, config)
                truncated = impact(db, "g", "C0")
                self.assertEqual(truncated["retirement"], "unestablished")
                self.assertEqual(truncated["roots"][0]["inventory"]["coverage"], "truncated")
                with patch("counterfoil.service.invoke", return_value=dict(reply, sessions=[], members=[])):
                    observe_inventory(db, revision, item, config)
                db.record(revision, "obligation", {"name": "check downstream pool", "state": "pending"})
                self.assertEqual(impact(db, "g", "C0")["retirement"], "unestablished")
                with patch("counterfoil.service.invoke", return_value=dict(reply, instance="wrong")):
                    observe_inventory(db, revision, item, config)
                self.assertEqual(impact(db, "g", "C0")["roots"][0]["inventory"]["coverage"], "unavailable")
            with patch("time.time", return_value=116):
                self.assertEqual(impact(db, "g", "C0")["roots"][0]["inventory"]["coverage"], "stale")

    def test_vault_lease_input_uses_exact_audit_hash_and_exports_no_identifier(self):
        import io
        import json
        from counterfoil.worker import vault_rotation

        expected = "hmac-sha256:" + "a" * 64
        wrong = "hmac-sha256:" + "b" * 64
        def audit_line(lease_hash, at, **changes):
            return json.dumps(dict({"type": "response", "request": {"path": "sys/leases/revoke",
                                    "data": {"lease_id": lease_hash}}, "time": at}, **changes))

        with tempfile.TemporaryDirectory() as folder:
            audit = Path(folder) / "audit"
            audit.write_text("\n".join([
                audit_line(expected, "2025-01-01T00:00:00Z"),
                audit_line(wrong, "2025-01-01T00:05:00Z"),
                audit_line(expected, "2025-01-01T00:06:00Z", error="denied"),
            ]))
            rule = {"instance": "vault-fixture", "event": "lease-revoke",
                    "path": "sys/leases/revoke", "lease_hash": expected}
            with patch("counterfoil.worker.urlopen", return_value=io.BytesIO(b'{"cluster_id":"vault-fixture"}')):
                result = vault_rotation({"health_url": "fixture", "audit_file": str(audit)}, rule)
        self.assertEqual(result, {"recorded": True, "event_time": "2025-01-01T00:00:00Z",
                                  "actual_instance": "vault-fixture", "event": "lease-revoke"})

    def test_redis_binding_is_scoped_to_an_acl_user_and_server(self):
        item = dict(spec(), inventory={
            "kind": "redis", "source": "redis-inventory", "instance": "redis/1",
            "role": "reader", "max_age": 10,
        })
        with Ledger(":memory:") as db:
            db.register(item)
        request = inventory_binding(item)
        self.assertEqual(request["role"], "reader")
        self.assertNotIn("database", request)
        from counterfoil.discovery import valid_inventory
        self.assertTrue(valid_inventory({"sessions": [{"id": 4, "age_seconds": 0}],
                                        "members": [], "truncated": False}, redis=True))

    def test_recorded_vault_event_survives_later_empty_audit_window(self):
        from counterfoil.discovery import summarize_inventory

        events = [{"kind": "rotation-metadata", "data": {"source": "vault", "recorded": True,
                   "event": "lease-revoke", "event_time": "1970-01-01T00:01:40Z"}},
                  {"kind": "rotation-metadata", "data": {"source": "vault", "recorded": False}}]
        result = summarize_inventory(spec(), events, 105)
        self.assertEqual(result["coverage"], "not-configured")
        self.assertEqual(result["lifecycle"], [{"kind": "lease-revoke", "at": 100}])
        self.assertIsNone(result["rotation_at"])
