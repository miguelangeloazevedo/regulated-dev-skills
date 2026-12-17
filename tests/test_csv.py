"""CSV output contracts for records and snapshots."""
import csv
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_graph import FIXTURE, ROOT, TOOLS

RECORDS = ("id,type,title,status,stale,parents,children,verified_by,results,"
           "has_parent,has_verification,structurally_verified,gaps")
LINKS = "source,kind,target,source_status,target_status,target_exists"
EXAMPLE = ROOT / "examples/minimal-release"
VALIDATOR = [sys.executable, str(TOOLS / "validate.py"), "records", str(EXAMPLE / "quality"),
             "--roles", str(EXAMPLE / "quality/roles.yml"), "--project", str(EXAMPLE / "AGENTS.md")]
GRAPH = [sys.executable, str(TOOLS / "rds_graph.py"), "report"]
SNAPSHOT = GRAPH + ["--snapshot", str(FIXTURE), "--profile", "design-control"]


def run(command, *args):
    return subprocess.run([*command, *map(str, args)], capture_output=True)


def rows(data):
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")))


class CsvTests(unittest.TestCase):
    def test_records_and_links_columns_and_content(self):
        with tempfile.TemporaryDirectory() as directory:
            record_path = Path(directory) / "records.csv"
            link_path = Path(directory) / "links.csv"
            result = run(VALIDATOR, "--csv", record_path, "--csv-links", link_path)
            self.assertEqual(result.returncode, 0, result.stderr)
            records = record_path.read_bytes()
            links = link_path.read_bytes()
        self.assertEqual(records.splitlines()[0].decode(), RECORDS)
        self.assertEqual(links.splitlines()[0].decode(), LINKS)
        records_by_id = {row["id"]: row for row in rows(records)}
        self.assertIn("specifies:SPEC-1", records_by_id["SW-1"]["children"])
        self.assertEqual(records_by_id["SW-1"]["verified_by"], "TC-1")
        self.assertIn("TR-1=pass@", records_by_id["SW-1"]["results"])
        self.assertEqual(records_by_id["SW-1"]["structurally_verified"], "true")
        self.assertIn({"source": "SPEC-1", "kind": "specifies", "target": "SW-1",
                       "source_status": "approved", "target_status": "approved", "target_exists": "true"}, rows(links))

    def test_writers_quote_special_cells_and_guard_formula_prefixes(self):
        import rds_graph as graph

        expected = {}
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        for record, prefix in zip(data["records"], "=+-@\t\r"):
            record["title"] = prefix + 't, "é"\rnext\nline'
            expected[record["id"]] = "'" + record["title"]
        data["records"][0].update(id="=need", status="@status", links={"evidence": ["+doc"]})
        expected["'=need"] = expected.pop("DEMO-N")
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "snapshot.json"
            snapshot.write_text(json.dumps(data), encoding="utf-8")
            loaded = graph.load_snapshot(snapshot)
            table = Path(directory) / "records.csv"
            links = Path(directory) / "links.csv"
            graph.write_records_csv(loaded, table)
            graph.write_links_csv(loaded, links)
            self.assertEqual({row["id"]: row["title"] for row in rows(table.read_bytes())
                              if row["id"] in expected}, expected)
            guarded = next(row for row in rows(links.read_bytes()) if row["source"] == "'=need")
        self.assertEqual(guarded, {"source": "'=need", "kind": "evidence", "target": "'+doc",
                                   "source_status": "'@status", "target_status": "", "target_exists": "false"})

    def test_formula_guard_covers_leading_spaces_and_line_breaks(self):
        import rds_graph as graph
        for value in ("  =1+1", " @cmd", "\n=1+1", "\r\n-1"):
            with self.subTest(value=value):
                self.assertEqual(graph._cell(value), "'" + value)
        self.assertEqual(graph._cell("plain - text"), "plain - text")

    def test_excel_and_stdout_are_byte_exact_on_both_commands(self):
        for command, option, header in ((VALIDATOR, "--csv", RECORDS), (SNAPSHOT, "--csv-links", LINKS)):
            for excel in (False, True):
                with self.subTest(command=command[1], excel=excel):
                    result = run(command, option, "-", *(["--csv-excel"] if excel else []))
                    self.assertEqual(result.returncode, 0, result.stderr)
                    ending = b"\r\n" if excel else b"\n"
                    bom = b"\xef\xbb\xbf" if excel else b""
                    self.assertTrue(result.stdout.startswith(bom + header.encode() + ending))
                    self.assertTrue(all(line.endswith(ending) for line in result.stdout.splitlines(keepends=True)))
                    if not excel:
                        self.assertNotIn(b"\r", result.stdout)
                    self.assertNotIn(b"structural_only", result.stdout)
                    self.assertIn(b"structur", result.stderr.lower())

    def test_release_hold_is_unchanged_when_exporting(self):
        result = run(VALIDATOR, "--report", "--release", "--csv", "-")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stdout.splitlines()[0].decode(), RECORDS)
        report, _ = json.JSONDecoder().raw_decode(result.stderr.decode())
        self.assertEqual(report["coverage_scope"], "structural_only")
        self.assertIn(b"RDS425", result.stderr)

    def test_report_json_uses_the_same_shape_for_either_source(self):
        snapshot = run(SNAPSHOT, "--json", "--csv", "-")
        local = run(GRAPH, "--records", EXAMPLE / "quality", "--roles", EXAMPLE / "quality/roles.yml",
                    "--project", EXAMPLE / "AGENTS.md", "--json")
        self.assertEqual((snapshot.returncode, local.returncode), (0, 0), (snapshot.stderr, local.stderr))
        self.assertEqual(snapshot.stdout.splitlines()[0].decode(), RECORDS)
        s = json.loads(snapshot.stderr)
        r = json.loads(local.stdout)
        self.assertEqual(set(s), set(r))
        self.assertEqual(r["coverage_scope"], "structural_only")
        self.assertEqual(s["host_status"]["Covered"], ["DEMO-R2"])

    def test_bad_output_path_reports_code(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "missing" / "out.csv"
            result = run(SNAPSHOT, "--json", "--csv", output)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("RDS506", {d["code"] for d in json.loads(result.stdout)["diagnostics"]})
            result = run(VALIDATOR, "--csv", output)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"RDS506", result.stdout)

    def test_bundled_validator_without_graph_module_explains_csv_need(self):
        bundle = ROOT / "skills/gates/setup/scripts"
        self.assertEqual((bundle / "validate.py").read_bytes(), (TOOLS / "validate.py").read_bytes())
        with tempfile.TemporaryDirectory() as directory:
            for name in ("validate.py", "rds_yaml.py"):
                (Path(directory) / name).write_bytes((bundle / name).read_bytes())
            plain = run([sys.executable, str(Path(directory) / "validate.py"), "records", str(EXAMPLE / "quality")])
            export = run([sys.executable, str(Path(directory) / "validate.py"), "records", str(EXAMPLE / "quality"),
                          "--csv", "-"])
        self.assertNotIn(b"rds_graph", plain.stderr)
        self.assertEqual(export.returncode, 2)
        self.assertIn(b"need rds_graph.py in the same folder as validate.py", export.stderr)

    def test_conflicting_stdout_destinations_are_refused(self):
        for command in (VALIDATOR, SNAPSHOT):
            with self.subTest(command=command[1]):
                result = run(command, "--csv", "-", "--csv-links", "-")
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertIn(b"distinct destinations", result.stderr)

    def test_incomplete_snapshot_and_malformed_json_reports(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        data.update(complete=False, gaps=[{"code": "fixture-gap", "detail": "Collection stopped early"}])
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "snapshot.json"
            snapshot.write_text(json.dumps(data), encoding="utf-8")
            result = run(GRAPH, "--snapshot", snapshot, "--json")
            report = json.loads(result.stdout)
            self.assertEqual(result.returncode, 0)
            self.assertFalse(report["complete"])
            self.assertEqual(report["gaps"], data["gaps"])
            self.assertTrue(any("incomplete" in limit for limit in report["limitations"]))
            snapshot.write_text("{}", encoding="utf-8")
            result = run(GRAPH, "--snapshot", snapshot, "--json")
            self.assertEqual(result.returncode, 1)
            self.assertEqual(json.loads(result.stdout)["diagnostics"][0]["code"], "RDS501")
