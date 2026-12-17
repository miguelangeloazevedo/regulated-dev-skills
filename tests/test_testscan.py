"""Exercise opt-in static references against local records and a replayed snapshot."""
import csv
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_jira_reader import ENV, Replay, fixture

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests/fixtures/testscan'
EXAMPLE = ROOT / 'examples/infusion-rate-check'
sys.path.insert(0, str(ROOT / 'tools'))
import rds_graph


class TestScan(unittest.TestCase):
    def test_graph_report_is_opt_in_and_does_not_change_coverage(self):
        command = [sys.executable, str(ROOT / 'tools/rds_graph.py'), 'report', '--records',
                   str(EXAMPLE / 'quality'), '--roles', str(EXAMPLE / 'quality/roles.yml'),
                   '--project', str(EXAMPLE / 'AGENTS.md'), '--json']
        plain = json.loads(subprocess.check_output(command))
        self.assertNotIn('test_code', plain)
        scanned = subprocess.run(command + ['--scan-tests', str(FIXTURES / 'python')],
                                 capture_output=True, text=True)
        self.assertEqual(scanned.returncode, 0, scanned.stderr)
        report = json.loads(scanned.stdout)
        scan = report.pop('test_code')
        self.assertEqual(plain, report)
        self.assertEqual(scan['scope'], 'static_reference_only')
        self.assertIn('SW-1', scan['units'][0]['ids'])
        self.assertIn('TC-1', scan['test_cases_referenced'])
        self.assertIn('TC-2', scan['test_cases_unreferenced'])
        self.assertIn('SYS-2', scan['requirements_unreferenced'])
        self.assertEqual(scan['unreferenced_count'], 1)

    def graph(self):
        return rds_graph.load_records_dir(EXAMPLE / 'quality', EXAMPLE / 'quality/roles.yml', EXAMPLE / 'AGENTS.md')

    def test_supported_conventions_discover_test_units(self):
        from rds_testscan import scan
        graph = self.graph()
        expected = {
            'python': {'test_rate': {'RC-1', 'SPEC-1', 'SW-1', 'TC-1', 'SYS-1'}},
            'javascript': {'SYS-1 {rate}': {'SYS-1'}, 'SW-1 accepts a rate': {'RC-1', 'SW-1', 'TC-1'},
                           'SYS-2': {'SYS-2'}, 'SPEC-1 handles %s': {'SPEC-1', 'UN-1'}},
            'typescript': {'DC-100005 with DC-100004': set()},
            'java': {'rate': {'SYS-1', 'RC-1', 'SW-1', 'TC-1', 'SPEC-1'}},
            'kotlin': {'SW-1 accepts the rate': {'SYS-1', 'RC-1', 'SW-1', 'TC-1'}},
            'csharp': {'Rate': {'SYS-1', 'TC-1', 'RC-1'}, 'Stops': {'SPEC-1'}},
            'go': {'TestRate': {'SYS-1'}, 'SW-1 accepts a rate': {'SW-1', 'TC-1'}},
            'rust': {'rate': {'SYS-1', 'TC-1'}},
            'c': {'Rates.Accepted': {'SYS-1', 'TC-1'}},
            'cpp': {'Rates.Accepted': {'TC-1'}, 'Rates.Bounds': {'RC-1'},
                    'SW-1 accepts a rate': {'SW-1', 'SPEC-1'}, 'SYS-1 within bounds': {'SYS-1', 'TC-2'},
                    'SW-2 stops': {'SW-2', 'TC-3'}},
            'gherkin': {'SW-1 accepts a valid rate': {'SYS-1', 'SW-1', 'RC-1', 'TC-1'},
                        'SPEC-1 stops the pump': {'SYS-1', 'SPEC-1', 'TC-2'}},
        }
        for language, units in expected.items():
            with self.subTest(language=language):
                result = scan(FIXTURES / language, graph, list_unreferenced=True)
                self.assertTrue(result['complete'], result['gaps'])
                actual = {u['unit']: set(u['ids']) for u in result['units']}
                actual.update({u['unit']: set() for u in result['unreferenced_units'] if u['unit'] != 'test_without_reference'})
                self.assertEqual(actual, units)

    def test_jira_keys_are_loaded_from_a_snapshot_written_by_the_reader(self):
        from rds_hosts import write_snapshot
        from rds_jira import Jira, prepare_mapping
        from rds_testscan import scan
        with patch.dict(os.environ, ENV, clear=True):
            snapshot = Jira(Replay()).snapshot(prepare_mapping(fixture('mapping')))
        with tempfile.TemporaryDirectory() as directory:
            write_snapshot(snapshot, directory)
            result = scan(FIXTURES / 'typescript', rds_graph.load_snapshot(Path(directory) / 'snapshot.json'))
        self.assertTrue(result['complete'], result['gaps'])
        self.assertEqual(result['units'][0]['ids'], ['DC-100001', 'DC-100004', 'DC-100005'])
        self.assertEqual(result['unknown_ids'], [])
        self.assertEqual(result['disagreements'], [])
        self.assertEqual(result['units'][0]['references'][-1], {
            'file': '__tests__/rates.ts', 'line': 2, 'id': 'DC-100001', 'kind': 'comment'})

    def test_python_recognises_unittest_inheritance_and_comment_locations(self):
        from rds_testscan import extract_references
        text = ('from unittest import TestCase as Base\n'
                'class Example(Base):\n'
                '    # SYS-1\n'
                '    def test_rate(self):\n'
                '        """A check for SW-1."""\n'
                '        pass  # TC-1\n'
                '        # RC-1\n'
                '    def helper(self):\n'
                '        # TR-1\n'
                '        pass\n')
        self.assertEqual([(r['id'], r['line']) for r in extract_references('example.py', text)],
                         [('SYS-1', 3), ('SW-1', 5), ('TC-1', 6), ('RC-1', 7)])

    def test_source_reference_fallback_accepts_custom_patterns_and_urls(self):
        from rds_testscan import extract_references
        text = '# preSW-1 and SW-1x\nurl = "https://example.invalid/SW-2"  # C-10\n'
        self.assertEqual(extract_references('rate.py', text, [r'C-[0-9]+']), [
            {'id': rid, 'line': 2, 'context': text.splitlines()[1]} for rid in ('C-10', 'SW-2')])

    def test_gaps_distinguish_parse_read_size_and_file_count(self):
        from rds_testscan import scan
        graph = self.graph()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test_bad.py').write_text('def test_bad(:\n')
            (root / 'test_large.py').write_bytes(b' ' * 65)
            (root / 'test_link.py').symlink_to(root / 'test_bad.py')
            (root / 'test_ok.py').write_text('def test_ok(): pass\n')
            with patch('rds_testscan.MAX_BYTES', 64), patch('rds_testscan.MAX_FILES', 3):
                report = scan(root, graph)
        self.assertFalse(report['complete'])
        self.assertEqual({g['object']: g['code'] for g in report['gaps']}, {
            'test_bad.py': 'RDS600', 'test_large.py': 'RDS602', 'test_link.py': 'RDS601', '.': 'RDS603'})

    def test_bad_brace_file_is_reported_not_partially_counted(self):
        from rds_testscan import scan
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'rate.spec.js').write_text("test('TC-1', () => {\n")
            result = scan(directory, self.graph())
        self.assertEqual(result['gaps'][0]['code'], 'RDS600')
        self.assertEqual(result['units'], [])

    def test_findings_report_unknown_retired_and_disagreeing_ids(self):
        from rds_testscan import scan
        graph = self.graph()
        graph.records['SW-2']['status'] = 'obsolete'
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'test_rate.py').write_text(
                'def test_rate():\n    """TC-1, SW-2 and TC-999."""\n')
            result = scan(directory, graph)
        self.assertEqual(result['unknown_ids'], ['TC-999'])
        self.assertEqual(result['retired_ids'], ['SW-2'])
        self.assertEqual(result['disagreements'], [
            {'file': 'test_rate.py', 'line': 1, 'unit': 'test_rate', 'test_case': 'TC-1', 'requirement': 'SW-2'}])
        self.assertEqual({d['code'] for d in result['diagnostics']}, {'RDS604', 'RDS605', 'RDS606'})

    def test_incomplete_graph_is_not_reported_as_complete(self):
        from rds_testscan import scan
        graph = self.graph()
        graph.complete = False
        result = scan(FIXTURES / 'python', graph)
        self.assertFalse(result['complete'])
        self.assertFalse(result['graph_complete'])
        self.assertTrue(result['units'])

    def test_cli_globs_csv_and_unreferenced_list(self):
        command = [sys.executable, str(ROOT / 'tools/rds_testscan.py'), 'scan', '--records', str(EXAMPLE / 'quality'),
                   '--roles', str(EXAMPLE / 'quality/roles.yml'), '--project', str(EXAMPLE / 'AGENTS.md'),
                   '--json', '--list-unreferenced', '--csv-excel']
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'suite.js').write_text("test('=SW-1', () => {\n // SW-1\n});\ntest('no trace', () => {});\n")
            (root / 'skip.js').write_text('broken {')
            (root / 'test_default.py').write_text('def test_bad(:\n')
            proc = subprocess.run(command + ['--root', str(root), '--include', '**/*.js', '--exclude', 'skip.js',
                                              '--csv', '-'], capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stderr)
        self.assertEqual(report['unreferenced_units'][0]['unit'], 'no trace')
        self.assertTrue(proc.stdout.startswith(b'\xef\xbb\xbf'))
        self.assertEqual(proc.stdout.count(b'\r\n'), 2)
        self.assertEqual(list(csv.reader(proc.stdout.decode('utf-8-sig').splitlines())), [
            ['file', 'line', 'unit', 'id', 'id_exists', 'id_type', 'id_status', 'kind'],
            ['suite.js', '1', "'=SW-1", 'SW-1', 'true', 'sw', 'approved', 'name']])
