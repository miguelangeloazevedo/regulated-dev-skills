"""Replay synthetic Jira and Xray responses without accessing either host."""
from contextlib import redirect_stderr, redirect_stdout
import csv
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests/fixtures/jira-results'
sys.path.insert(0, str(ROOT / 'tools'))

import rds_audit
import rds_graph
import rds_impact
import rds_jira
from rds_hosts import HostError, canonical

SITE = 'https://example.invalid'
CLIENT_ID, SECRET, TOKEN = ('synthetic-xray-client', 'synthetic-xray-secret', 'synthetic-xray-token')
ENV = {'RDS_JIRA_SITE': SITE, 'RDS_JIRA_EMAIL': 'mira@example.invalid',
       'RDS_JIRA_API_TOKEN': 'synthetic-jira-api', 'XRAY_CLIENT_ID': CLIENT_ID,
       'XRAY_CLIENT_SECRET': SECRET, 'XRAY_BASE_URL': SITE}
FIELD = {'source': 'field', 'field': 'Result', 'map': {'Green': 'pass', 'Red': 'fail'}}
XRAY = {'source': 'xray-cloud', 'map': {'PASSED': 'pass', 'FAILED': 'fail', 'TODO': 'pass', 'WAIVED': 'blocked'}}
MAPPING = {'projects': ['DC'], 'work_types': {'tr': ['Test Execution'], 'tc': ['Test']},
           'status_overrides': {'tr': {'approved': ['Done']}}, 'links': [
               {'type': 'Evidence', 'outward': 'has evidence', 'inward': 'supports',
                'stored_on': 'outward', 'as': 'evidence'}]}
LINK = {'id': '100', 'name': 'Evidence', 'outward': 'has evidence', 'inward': 'supports'}


class Replay:
    def __init__(self):
        self.issues = [self.issue(n, 'Test', '1') for n in range(1, 5)]
        self.issues.extend(self.issue(n, 'Test Execution', '2') for n in range(5, 10))
        for issue, value in zip(self.issues[4:], ({'value': 'Green'}, 'Red', 'Uncertain', '', {'name': 'Green'})):
            issue['fields']['customfield_12'] = value
        self.issues[4]['fields']['issuelinks'] = [{'id': '101', 'type': LINK, 'outwardIssue': {'key': 'DC-100001'}}]
        self.issues[0]['fields']['issuelinks'] = [{'id': '101', 'type': LINK, 'inwardIssue': {'key': 'DC-100005'}}]
        self.auth = (200, {}, json.dumps(TOKEN))
        self.bulk_error = None
        self.page_error = None
        self.history_issue_id = '1005'
        self.retry = False
        self.result_fields = [{'id': 'customfield_12', 'name': 'Result'}]
        self.auth_count = 0
        self.batches = []
        self.offsets = []
        self.searched_fields = []
        self.xray = json.loads((FIXTURES / 'xray.json').read_text(encoding='utf-8'))

    @staticmethod
    def issue(n, name, type_id):
        return {'key': f'DC-{100000 + n}', 'id': str(1000 + n), 'fields': {
            'summary': f'{name} {n}', 'issuetype': {'name': name, 'id': type_id}, 'status': {'name': 'Done'},
            'project': {'key': 'DC'}, 'issuelinks': []}}

    def __call__(self, method, url, headers, body):
        assert url.startswith(SITE + '/'), url
        path = urlsplit(url).path
        if path.startswith('/rest/api/3/'):
            return 200, {}, self.jira(path[12:], body)
        assert method == 'POST'
        if path == '/api/v2/authenticate':
            self.auth_count += 1
            assert 'Authorization' not in headers
            assert headers['Content-Type'] == 'application/json'
            assert body == {'client_id': CLIENT_ID, 'client_secret': SECRET}
            return self.auth
        assert path == urlsplit(os.environ.get('XRAY_GRAPHQL_URL', SITE + '/api/v2/graphql')).path
        assert headers['Authorization'] == 'Bearer ' + TOKEN
        query, variables = body['query'], body.get('variables', {})
        if 'getTestExecutions(' in query:
            if self.retry:
                self.retry = False
                return 429, {'Retry-After': '0'}, SECRET
            if self.bulk_error is not None:
                return self.bulk_error
            limit = variables['limit']
            if 'testRuns(' not in query:
                return 200, {}, {'data': {'getTestExecutions': {'total': 1, 'start': 0, 'limit': limit,
                                                                'results': [{'issueId': '1005'}]}}}
            ids = variables['ids']
            self.batches.append(ids)
            assert 1 <= limit <= 100 and 1 <= variables['runLimit'] <= 100
            assert limit * (1 + variables['runLimit']) < 10000 and limit >= len(ids)
            empty = {'total': 0, 'start': 0, 'limit': variables['runLimit'], 'results': []}
            return 200, {}, {'data': {'getTestExecutions': {
                'total': len(ids), 'start': variables['start'], 'limit': limit,
                'results': [{'issueId': i, 'testRuns': self.xray['first'] if i == '1005' else empty} for i in ids]}}}
        assert 'getTestExecution(' in query and variables['id'] == '1005'
        assert 1 <= variables['runLimit'] <= 100
        self.offsets.append(variables['start'])
        if self.page_error is not None:
            return self.page_error
        return 200, {}, {'data': {'getTestExecution': {'issueId': '1005', 'testRuns': self.xray['next']}}}

    def jira(self, path, body):
        if path == 'field':
            return self.result_fields
        if path == 'issueLinkType':
            return {'issueLinkTypes': [LINK]}
        if path == 'project/DC/statuses':
            return [{'id': type_id, 'name': name, 'statuses': [{'id': '3', 'name': 'Done'}]}
                    for type_id, name in (('1', 'Test'), ('2', 'Test Execution'))]
        if path == 'search/jql':
            self.searched_fields = body['fields']
            return {'issues': self.issues, 'isLast': True}
        if path == 'changelog/bulkfetch':
            return {'issueChangeLogs': [{'issueId': self.history_issue_id, 'changeHistories': [
                {'id': '1', 'created': '2026-03-05T10:00:00Z', 'author': {'accountId': 'operator'},
                 'items': [{'field': 'status', 'fromString': 'Pending', 'toString': 'Done'}]}]}]}
        assert path.startswith('issue/') and path.endswith('/comment'), path
        return {'comments': [], 'startAt': 0, 'total': 0}


class JiraResults(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, ENV, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        site = patch.object(rds_jira, 'SITE', r'https://example\.invalid')
        site.start()
        self.addCleanup(site.stop)
        self.replay = Replay()
        self.jira = rds_jira.Jira(self.replay)

    @staticmethod
    def mapping(rule):
        return rds_jira.prepare_mapping(dict(MAPPING, test_results=rule))

    def run_snapshot(self, rule=XRAY, **options):
        return self.jira.snapshot(self.mapping(rule), **options)

    def assert_no_secrets(self, text):
        for value in (CLIENT_ID, SECRET, TOKEN):
            self.assertNotIn(value, text)

    def test_jira_field_results_and_legacy_bytes(self):
        with patch('rds_hosts.utc', return_value='2026-03-05T10:15:00+00:00'):
            legacy = self.jira.snapshot(rds_jira.prepare_mapping(MAPPING), with_events=True)
        self.assertEqual(canonical(legacy) + b'\n', (FIXTURES / 'legacy-snapshot.json').read_bytes())
        out = self.run_snapshot(FIELD)
        records = {r['id']: r for r in out['records'] if r['type'] == 'tr'}
        self.assertEqual(out['source']['test_results'], 'jira-field')
        self.assertIn('customfield_12', self.replay.searched_fields)
        self.assertEqual(self.replay.auth_count, 0)
        for key, raw, expected in (('DC-100005', 'Green', 'pass'), ('DC-100006', 'Red', 'fail'),
                                    ('DC-100007', 'Uncertain', 'unknown'), ('DC-100008', '', 'unknown'),
                                    ('DC-100009', 'Green', 'pass')):
            with self.subTest(key=key):
                row = records[key]
                self.assertEqual(row['fields'], {'outcome': expected, 'host_outcome': raw, 'outcome_source': 'jira-field'})
                self.assertNotIn('approval', row)
                self.assertNotIn('signed_by', row['fields'])
        self.assertEqual(sorted(g['code'] for g in out['gaps']), ['RDS712', 'RDS713'])

    def test_check_mapping_accepts_field_and_xray(self):
        resolved, gaps = self.jira.check_mapping(self.mapping(FIELD))
        self.assertEqual(gaps, [])
        self.assertEqual(resolved['fields']['Result'], 'customfield_12')
        _, gaps = self.jira.check_mapping(self.mapping(XRAY))
        self.assertEqual(gaps, [])
        self.assertEqual(self.replay.auth_count, 1)

    def test_check_mapping_refuses_invalid_shape_empty_map_and_invalid_outcome(self):
        for rule in (None, {}, {'source': 'other', 'map': {'x': 'pass'}}, dict(FIELD, field=''),
                     dict(FIELD, map={}), dict(XRAY, map={'PASSED': 'unknown'}), dict(XRAY, map=['pass']),
                     dict(XRAY, client_secret='not-a-mapping-key')):
            with self.subTest(rule=rule), self.assertRaisesRegex(HostError, 'RDS702'):
                self.mapping(rule)

    def test_check_mapping_refuses_missing_and_ambiguous_field(self):
        for fields, code in (([], 'RDS703'), (self.replay.result_fields * 2, 'RDS704')):
            with self.subTest(code=code):
                self.replay.result_fields = fields
                _, gaps = self.jira.check_mapping(self.mapping(FIELD))
                self.assertEqual([g['code'] for g in gaps], [code])

    def test_xray_runs_follow_pages_and_batch_executions(self):
        self.replay.issues.extend(self.replay.issue(n, 'Test Execution', '2') for n in range(10, 105))
        with patch.dict(os.environ, {'XRAY_GRAPHQL_URL': SITE + '/graphql?region=sample'}):
            out = self.run_snapshot()
        rows = {r['id']: r for r in out['records']}
        self.assertEqual(self.replay.auth_count, 1)
        self.assertEqual(len(self.replay.batches), 2)
        self.assertEqual(sorted(i for batch in self.replay.batches for i in batch),
                         sorted(str(n) for n in range(1005, 1105)))
        self.assertEqual(self.replay.offsets, [3])
        self.assertEqual(out['source']['test_results'], 'xray-cloud')
        self.assertNotIn('/graphql', json.dumps(out['source']))
        self.assertNotIn('DC-100005', rows)
        self.assertEqual(rows['DC-100006']['fields'], {'outcome': 'unknown'})
        self.assertEqual([g['code'] for g in out['gaps']], ['RDS714'])
        for n, outcome, status in ((1, 'pass', 'PASSED'), (2, 'fail', 'FAILED'),
                                   (3, 'unknown', 'TODO'), (4, 'blocked', 'WAIVED')):
            with self.subTest(status=status):
                row = rows[f'DC-100005:DC-{100000 + n}']
                self.assertEqual(row['title'], f'DC-{100000 + n} in DC-100005')
                self.assertEqual(row['status'], 'approved')
                self.assertEqual(row['host_status'], 'Done')
                self.assertEqual(row['url'], SITE + '/browse/DC-100005')
                self.assertEqual(row['links'], {'evidence': ['DC-100001'], 'result_of': [f'DC-{100000 + n}']})
                expected = {'outcome': outcome, 'outcome_source': 'xray-cloud', 'host_outcome': status,
                            'execution': 'DC-100005', 'run_status': status}
                if n == 1:
                    expected['finished_on'] = '2026-03-05T10:12:00Z'
                self.assertEqual(row['fields'], expected)
                self.assertNotIn('approval', row)
        self.assert_no_secrets(json.dumps(out))

    def test_missing_credentials_auth_and_graphql_errors_refuse_mapping_and_snapshot(self):
        for failure, code in (('XRAY_CLIENT_ID', 'RDS709'), ('XRAY_CLIENT_SECRET', 'RDS709'),
                              ('401', 'RDS700'), ('errors', 'RDS715')):
            with self.subTest(failure=failure), patch.dict(os.environ, ENV, clear=True):
                self.replay = Replay()
                jira = rds_jira.Jira(self.replay)
                if failure.startswith('XRAY_'):
                    del os.environ[failure]
                elif failure == '401':
                    self.replay.auth = (401, {}, SECRET + CLIENT_ID + TOKEN)
                else:
                    self.replay.bulk_error = (200, {}, {'errors': [{'message': CLIENT_ID + SECRET + TOKEN}],
                                                       'data': {'getTestExecutions': {'total': 0, 'results': []}}})
                out = jira.snapshot(self.mapping(XRAY))
                self.assertFalse(out['complete'])
                self.assertEqual([g['code'] for g in out['gaps']], [code])
                self.assert_no_secrets(json.dumps(out))
                self.assertFalse(any(row['type'] == 'tr' for row in out['records']))
                _, gaps = jira.check_mapping(self.mapping(XRAY))
                self.assertEqual([g['code'] for g in gaps], [code])
                self.assert_no_secrets(json.dumps(gaps))

    def test_failure_after_first_run_page_retains_readable_rows_and_hides_secrets(self):
        self.replay.page_error = (403, {}, {'errors': [{'message': TOKEN + SECRET + CLIENT_ID}]})
        out = self.run_snapshot(dict(XRAY, map=dict(XRAY['map'], TODO='blocked')))
        self.assertFalse(out['complete'])
        self.assertIn('RDS700', [g['code'] for g in out['gaps']])
        ids = {row['id'] for row in out['records']}
        self.assertIn('DC-100005:DC-100001', ids)
        self.assertNotIn('DC-100005:DC-100004', ids)
        self.assertNotIn('DC-100005', ids)
        self.assert_no_secrets(json.dumps(out))

    def test_xray_malformed_page_and_echoed_credentials_are_not_exported(self):
        self.replay.xray['first']['results'][0]['status']['name'] = TOKEN
        self.replay.xray['next']['start'] = 0
        out = self.run_snapshot()
        self.assertFalse(out['complete'])
        self.assertEqual(sum(g['code'] == 'RDS701' for g in out['gaps']), 2)
        self.assert_no_secrets(json.dumps(out))
        ids = {row['id'] for row in out['records']}
        self.assertNotIn('DC-100005:DC-100001', ids)
        self.assertIn('DC-100005:DC-100002', ids)
        self.assertNotIn('DC-100005:DC-100004', ids)

    def test_xray_confirmed_empty_execution_is_unchanged(self):
        self.replay.history_issue_id = '1006'
        old = self.jira.snapshot(rds_jira.prepare_mapping(MAPPING), with_events=True)
        new = self.run_snapshot(with_events=True)
        self.assertNotIn('DC-100005', {r['id'] for r in new['records']})
        for field in ('records', 'events'):
            key = 'id' if field == 'records' else 'record'
            self.assertEqual([row for row in old[field] if row[key] == 'DC-100006'],
                             [row for row in new[field] if row[key] == 'DC-100006'])

    def test_xray_retries_429_using_retry_after(self):
        self.replay.retry = True
        out = self.run_snapshot()
        self.assertFalse(self.replay.retry)
        self.assertEqual(self.replay.auth_count, 1)
        self.assertIn('DC-100005:DC-100001', {r['id'] for r in out['records']})
        self.assertNotIn('RDS700', [g['code'] for g in out['gaps']])

    def test_cli_errors_do_not_print_credentials(self):
        self.replay.auth = (401, {}, TOKEN + CLIENT_ID + SECRET)
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(rds_jira, 'Jira', return_value=self.jira), patch.object(
                rds_jira, 'load_mapping', return_value=dict(MAPPING, test_results=XRAY)), redirect_stdout(stdout), redirect_stderr(stderr):
            code = rds_jira.main(['check-mapping', 'unused.json'])
        self.assertEqual(code, 1)
        self.assertIn('RDS700', stderr.getvalue())
        self.assert_no_secrets(stdout.getvalue() + stderr.getvalue())

    def test_report_csv_audit_and_impact_read_run_records(self):
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            folder = Path(folder)
            mapping = folder / 'mapping.json'
            mapping.write_bytes(canonical(dict(MAPPING, test_results=XRAY)))
            out = self.run_snapshot(with_events=True)
            path, csv_path = folder / 'snapshot.json', folder / 'report.csv'
            path.write_bytes(canonical(out))
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                rds_graph.main(['report', '--snapshot', str(path), '--csv', str(csv_path), '--json'])
            self.assertIn('DC-100005:DC-100001', json.dumps(json.loads(stdout.getvalue())))
            with csv_path.open(newline='', encoding='utf-8') as handle:
                reader = csv.DictReader(handle)
                self.assertEqual(tuple(reader.fieldnames), rds_graph.RECORDS_COLUMNS)
                self.assertEqual(next(row for row in reader if row['id'] == 'DC-100001')['results'], 'DC-100005:DC-100001=pass@')
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                rds_impact.main(['analyse', '--snapshot', str(path), '--records', 'DC-100001', '--json'])
            impact = json.loads(stdout.getvalue())
            self.assertTrue(any(row['id'] == 'DC-100005:DC-100001' for row in impact['suspect']))
            trail = rds_audit.collect({'jira_mapping': mapping}, transport=self.replay)
            self.assertEqual(trail.sources['jira']['records']['DC-100005:DC-100001']['fields']['outcome'], 'pass')
            self.assertTrue(any(e['record'] == 'DC-100005:DC-100001' for e in trail.events))
            self.assertEqual(rds_audit.check(trail, checks='preservation')['findings'], [])
            self.assert_no_secrets(b'\n'.join(trail.raw.values()).decode())


if __name__ == '__main__':
    unittest.main()
