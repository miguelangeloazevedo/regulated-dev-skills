"""Local graph, profile and snapshot checks."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
FIXTURE = ROOT / "tests/fixtures/snapshots/design-control.json"
sys.path.insert(0, str(TOOLS))


class GraphTests(unittest.TestCase):
    def test_standalone_matches_validator(self):
        import rds_graph as graph

        for name in ("minimal-release", "infusion-rate-check", "desk-break-reminder"):
            with self.subTest(example=name):
                example = ROOT / "examples" / name
                quality = example / "quality"
                project = example / "AGENTS.md"
                roles = quality / "roles.yml"
                args = ["--roles", str(roles), "--project", str(project)]
                check = subprocess.run([sys.executable, str(TOOLS / "validate.py"),
                                        "records", str(quality), "--report", *args],
                                       check=True, capture_output=True, text=True)
                expected, _ = json.JSONDecoder().raw_decode(check.stdout)
                result = graph.load_records_dir(quality, roles, project)
                self.assertEqual(result.coverage("standalone"), expected)
                self.assertTrue(result.records)
                self.assertTrue(result.records[next(iter(result.records))]["revision"])

    def test_design_control_uses_typed_links_and_evidence_not_host_status(self):
        import rds_graph as graph

        result = graph.load_snapshot(FIXTURE).report("design-control")
        coverage = result["coverage"]
        self.assertEqual(coverage["coverage_scope"], "structural_only")
        self.assertEqual(coverage["needs"], {"total": 2, "covered": ["DEMO-N", "DEMO-NT"]})
        self.assertEqual(coverage["requirements"], {"total": 2, "covered": ["DEMO-R"]})
        self.assertEqual(coverage["specifications"], {"total": 2, "covered": ["DEMO-S"]})
        self.assertEqual(coverage["tests"], {"total": 2, "covered": ["DEMO-T"]})
        self.assertEqual(coverage["specifications_without_requirement"], ["DEMO-S2"])
        self.assertEqual(coverage["tests_linked_to_nothing"], ["DEMO-T2"])
        self.assertEqual(coverage["requirement_sources"], {
            "need": ["DEMO-R"], "requirement": ["DEMO-R2"], "external_clause": ["DEMO-R2"]})
        self.assertEqual(result["host_status"]["Covered"], ["DEMO-R2"])
        self.assertIn("RDS505", {d["code"] for d in result["diagnostics"]})

    def test_walks_report_shortest_distances_and_skip_missing_records(self):
        import rds_graph as graph

        loaded = graph.load_snapshot(FIXTURE)
        self.assertEqual(loaded.ancestors("DEMO-R2"), {"DEMO-R": 1, "DEMO-N": 2, "DEMO-NT": 2})
        self.assertEqual(loaded.descendants("DEMO-N"), {"DEMO-R": 1, "DEMO-R2": 2, "DEMO-S": 2, "DEMO-T": 2})
        self.assertEqual(loaded.both("DEMO-T", max_depth=1), {"DEMO-R": 1, "DEMO-NT": 1})
        self.assertEqual(loaded.ancestors("DEMO-S2"), {})
        self.assertEqual(loaded.inverse["DEMO-ABSENT"], {"specifies": ["DEMO-S2"]})

    def test_malformed_snapshot_codes(self):
        import rds_graph as graph

        def changed(mutator):
            snapshot = json.loads(FIXTURE.read_text(encoding="utf-8"))
            mutator(snapshot)
            return json.dumps(snapshot)

        cases = [
            (None, "RDS500"),
            ("{", "RDS500"),
            ('{"records": [], "records": []}', "RDS500"),
            (changed(lambda s: s.update(format="rds-snapshot/2")), "RDS501"),
            (changed(lambda s: s.update(complete=1)), "RDS501"),
            (changed(lambda s: s.update(events=[{}])), "RDS501"),
            (changed(lambda s: s["records"][0].update(stale="false")), "RDS502"),
            (changed(lambda s: s["records"][0].update(external_refs=[None])), "RDS502"),
            (changed(lambda s: s["records"][0].update(links={"invents": ["DEMO-R"]})), "RDS503"),
            (changed(lambda s: s["records"][0].update(links={"evidence": "fixture-doc-one"})), "RDS503"),
            (changed(lambda s: s["records"].append(s["records"][0])), "RDS504"),
        ]
        with tempfile.TemporaryDirectory() as directory:
            for i, (text, code) in enumerate(cases):
                with self.subTest(case=i):
                    path = Path(directory) / str(i)
                    if text is not None:
                        path.write_text(text, encoding="utf-8")
                    with self.assertRaises(graph.GraphError) as caught:
                        graph.load_snapshot(path)
                    self.assertEqual(caught.exception.code, code)
