from contextlib import redirect_stdout
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from counterfoil.cli import main
from counterfoil.core import Ledger
from counterfoil.impact import impact
from test_core import KEY, spec


class ImpactTest(unittest.TestCase):
    def test_traversal_deduplicates_cycles_and_keeps_generations_distinct(self):
        child = dict(KEY, grant="child")
        leaf = dict(KEY, grant="leaf")
        newer = dict(KEY, generation="C1")

        def declare(key, *dependencies):
            return dict(spec(), **key, dependencies=[
                {"relation": "depends-on", **target} for target in dependencies
            ])

        with tempfile.TemporaryDirectory() as directory, Ledger(Path(directory) / "state") as db:
            db.register(declare(KEY, leaf))
            db.register(declare(child, KEY))
            db.register(declare(leaf, child, KEY))
            db.register(declare(newer))
            db.register(declare(dict(child, generation="C1"), newer))
            result = impact(db, "g", "C0")

        self.assertEqual([entry["grant"] for entry in result["dependents"]], ["child", "leaf"])
        self.assertEqual(result["discovery_coverage"], "partial")
        self.assertEqual(result["retirement"], "unestablished")

    def test_unscoped_legacy_edge_is_reported_without_binding_to_a_generation(self):
        with tempfile.TemporaryDirectory() as directory, Ledger(Path(directory) / "state") as db:
            root = dict(spec(), dependencies=[])
            db.register(root)
            db.register(dict(spec(), grant="child", dependencies=[{"relation": "derived-from", "grant": "g"}]))
            result = impact(db, "g", "C0")

        self.assertEqual(result["dependents"], [])
        self.assertEqual(result["unresolved_links"][0]["declaration"]["grant"], "child")

    def test_cli_human_summary_preserves_json_default(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state"
            with Ledger(path) as db:
                revision = db.register(dict(spec(), dependencies=[]))
                db.record(revision, "obligation", {"name": "receipt", "state": "pending"})
                db.register(dict(spec(), grant="child", dependencies=[
                    {"relation": "depends-on", **KEY},
                    {"relation": "derived-from", "grant": KEY["grant"]},
                ]))
            outputs = []
            for options in ([], ["--format", "text"]):
                with patch("sys.argv", ["counterfoil", "--db", str(path), "impact", "g/C0", *options]):
                    with redirect_stdout(io.StringIO()) as output:
                        self.assertEqual(main(), 0)
                outputs.append(output.getvalue())

        self.assertEqual(json.loads(outputs[0])["schema"], "authority.impact.v1")
        self.assertIn("Discovery coverage: partial", outputs[1])
        self.assertIn("Retirement: unestablished", outputs[1])
        self.assertIn("Dependent declarations (1)", outputs[1])
        self.assertIn("Unresolved links (1)", outputs[1])
        self.assertIn("Pending obligation: receipt", outputs[1])
        self.assertIn("Unresolved gates: session", outputs[1])
