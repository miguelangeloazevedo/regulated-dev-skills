"""Exercise Jira reads and comment previews without network access."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
# This fictional host is used only by the injected transport.
SITE = 'https://' + '.'.join(('example', 'atlassian', 'net'))
ENV = {'RDS_JIRA_SITE': SITE, 'RDS_JIRA_EMAIL': 'mira@example.invalid',
       'RDS_JIRA_API_TOKEN': 'synthetic-sensitive-value'}


def fixture(name):
    return json.loads((ROOT / 'tests/fixtures/jira' / (name + '.json')).read_text())


class Replay:
    def __init__(self):
        self.data = fixture('responses')
        self.calls = []

    def __call__(self, method, url, headers, body):
        path = urlsplit(url).path.removeprefix('/rest/api/3/')
        query = urlsplit(url).query
        self.calls.append((method, path, body))
        self.assert_origin(url, headers)
        suffix = body.get('nextPageToken') if isinstance(body, dict) else None
        key = method + ' ' + path + (':' + suffix if suffix else '')
        if query:
            key += '?' + query
        status, response = self.data[key]
        return status, {}, response

    @staticmethod
    def assert_origin(url, headers):
        assert url.startswith(SITE + '/')
        assert headers['Authorization'].startswith('Basic ')


class JiraReader(unittest.TestCase):
    def setUp(self):
        from rds_jira import Jira, prepare_mapping
        self.env = patch.dict(os.environ, ENV, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.replay = Replay()
        self.jira = Jira(self.replay)
        self.mapping = prepare_mapping(fixture('mapping'))

    @staticmethod
    def records(result):
        return {r['id']: r for r in result['records']}

    def test_mapping_resolves_aliases_and_named_fields(self):
        resolved, gaps = self.jira.check_mapping(self.mapping)
        self.assertEqual(gaps, [])
        self.assertEqual(resolved['types']['DC']['10'], 'un')
        self.assertEqual(resolved['fields']['Type'], 'customfield_10')

    def test_renamed_link_and_description_drift_are_errors(self):
        for variant in ('renamed_link', 'inverted_text'):
            with self.subTest(variant=variant):
                self.replay.data['GET issueLinkType'][1] = fixture('variants')[variant]
                _, gaps = self.jira.check_mapping(self.mapping)
                self.assertIn('RDS703', [g['code'] for g in gaps])

    def test_duplicate_field_asks_for_id(self):
        fields = self.replay.data['GET field'][1]
        fields.append({'id': 'customfield_99', 'name': 'Type'})
        _, gaps = self.jira.check_mapping(self.mapping)
        self.assertTrue(any(g['code'] == 'RDS704' and 'field id' in g['detail'] for g in gaps))
        self.mapping['requirement_level']['field'] = 'customfield_10'
        self.mapping['content_fields'].remove('Type')
        self.assertEqual(self.jira.check_mapping(self.mapping)[1], [])

    def test_optional_cr_attendees_field_is_warning(self):
        fields = self.replay.data['GET field'][1]
        fields.pop(next(i for i, f in enumerate(fields) if f['name'] == 'Closure CCB attendees'))
        out = self.jira.snapshot(self.mapping)
        self.assertTrue(out['complete'])
        self.assertTrue(any(g['code'] == 'RDS705' for g in out['gaps']))

    def test_directed_links_and_roles(self):
        out = self.jira.snapshot(self.mapping)
        self.assertTrue(out['complete'], out['gaps'])
        r = self.records(out)
        self.assertEqual(r['DC-100002']['links'], {'derives_from': ['DC-100001']})
        self.assertEqual(r['DC-100003']['type'], 'sw')
        self.assertEqual(r['DC-100003']['roles'], ['risk_control'])
        self.assertEqual(r['DC-100004']['links']['specifies'], ['DC-100003'])
        self.assertEqual(r['DC-100005']['links'], {'validates': ['DC-100001'], 'verifies': ['DC-100004']})
        self.assertEqual(r['DC-100006']['fields']['outcome'], 'unknown')

    def test_opposite_end_disagreement_is_not_a_graph_edge(self):
        self.replay.data['POST search/jql:next / 2'][1] = fixture('variants')['disagree']
        out = self.jira.snapshot(self.mapping)
        self.assertFalse(out['complete'])
        self.assertIn('RDS706', [g['code'] for g in out['gaps']])
        self.assertNotIn('specifies', self.records(out)['DC-100004']['links'])

    def test_approval_and_staleness_from_history(self):
        out = self.jira.snapshot(self.mapping, with_events=True)
        r = self.records(out)
        self.assertEqual(r['DC-100002']['approval']['by'], 'mira-1')
        self.assertEqual(r['DC-100002']['approval']['on'], '2026-01-03T09:00:00+00:00')
        self.assertTrue(r['DC-100002']['stale'])
        self.assertEqual(r['DC-100002']['fields']['changed_after_approval'][0]['field'], 'summary')
        self.assertTrue(any(e['kind'] == 'comment' for e in out['events']))
        self.assertFalse(self.jira.snapshot(self.mapping)['events'])

    def test_cr_scope_and_predicates_require_history(self):
        r = self.records(self.jira.snapshot(self.mapping))['DC-100008']
        self.assertEqual(r['links']['affects'], ['DC-100003'])
        cr = r['fields']['change_request']
        self.assertTrue(cr['approved'])
        self.assertTrue(cr['authorised'])
        self.assertTrue(cr['approval_steps']['proposal']['actor_in_approvers'])
        self.replay.data['POST changelog/bulkfetch'][1]['issueChangeLogs'][-1]['changeHistories'].pop()
        r = self.records(self.jira.snapshot(self.mapping))['DC-100008']
        self.assertFalse(r['fields']['change_request']['authorised'])

    def test_truncated_search_and_failed_page_are_incomplete(self):
        for response, code in (([200, fixture('variants')['truncated']], 'RDS701'),
                               ([403, {'error': ENV['RDS_JIRA_API_TOKEN']}], 'RDS700')):
            with self.subTest(code=code):
                self.replay.data['POST search/jql:next / 2'] = response
                out = self.jira.snapshot(self.mapping)
                self.assertFalse(out['complete'])
                self.assertTrue(out['records'])
                self.assertIn(code, [g['code'] for g in out['gaps']])
                self.assertNotIn(ENV['RDS_JIRA_API_TOKEN'], json.dumps(out))

    def test_bulk_changelog_404_falls_back_to_offset_pages(self):
        self.replay.data['POST changelog/bulkfetch'] = [404, {}]
        out = self.jira.snapshot(self.mapping)
        self.assertTrue(out['complete'], out['gaps'])
        self.assertTrue(self.records(out)['DC-100002']['stale'])
        self.assertEqual(sum(p == 'issue/DC-100002/changelog' for _, p, _ in self.replay.calls), 2)

    def test_unmapped_type_is_reported(self):
        self.replay.data['POST search/jql:next / 2'][1]['issues'].append(fixture('variants')['unmapped'])
        out = self.jira.snapshot(self.mapping)
        self.assertIn('RDS707', [g['code'] for g in out['gaps']])
        self.assertEqual(out['unmapped'][0]['key'], 'DC-100009')
        _, gaps = self.jira.check_mapping(self.mapping)
        self.assertIn('RDS707', [g['code'] for g in gaps])

    def test_link_change_after_approval_marks_a_record_stale(self):
        history = self.replay.data['POST changelog/bulkfetch'][1]['issueChangeLogs'][0]['changeHistories'][-1]
        history['items'] = [{'field': 'Link', 'fromString': None, 'toString': 'DC-100005'}]
        record = self.records(self.jira.snapshot(self.mapping))['DC-100002']
        self.assertTrue(record['stale'])
        self.assertEqual(record['fields']['changed_after_approval'][0]['kind'], 'link')

    def test_preset_keeps_literal_product_data_and_attendee_names(self):
        from rds_jira import prepare_mapping
        design = prepare_mapping({'extend': 'design-control', 'projects': ['DC']})
        products = {rule['type']: (rule['outward'], rule['inward']) for rule in design['links']
                    if rule.get('external_kind') == 'product_data'}
        self.assertEqual(products, {
            'Product data - Stakeholder need / Requirements / Specification': ('defines', 'is defined by'),
            'Product data - Defects': ('affects', 'is affected by')})
        change = prepare_mapping({'extend': 'engineering-change', 'projects': ['DC']})
        self.assertEqual([step['approvers_field'] for step in change['change_request']['approval_steps']],
                         ['Change request CCB attendees', 'Change proposal CCB attendees', 'Closure CCB attendees'])

    def test_mapping_validation_and_yaml_extension(self):
        from rds_hosts import HostError, load_mapping
        from rds_jira import prepare_mapping
        with self.assertRaisesRegex(HostError, 'RDS702'):
            prepare_mapping({'extend': '../design-control'})
        with tempfile.TemporaryDirectory() as directory:
            f = Path(directory) / 'mapping.yml'
            f.write_text('extend: design-control\nprojects: [DC]\nwork_types:\n  un: [Stakeholder Need, User Need]\n')
            loaded = prepare_mapping(load_mapping(f))
            self.assertIn('User Need', loaded['work_types']['un'])
            self.assertIn('Requirement', loaded['work_types']['requirement'])

    def test_snapshot_manifest_covers_canonical_bytes(self):
        from rds_hosts import canonical, write_snapshot
        out = self.jira.snapshot(self.mapping)
        self.assertEqual(set(out), {'format', 'source', 'complete', 'gaps', 'records', 'events', 'unmapped'})
        self.assertEqual(out['format'], 'rds-snapshot/1')
        with tempfile.TemporaryDirectory() as directory:
            write_snapshot(out, directory)
            b = (Path(directory) / 'snapshot.json').read_bytes()
            self.assertEqual(b, canonical(out) + b'\n')
            self.assertEqual((Path(directory) / 'MANIFEST.sha256').read_text(),
                             hashlib.sha256(b).hexdigest() + '  snapshot.json\n')

    def test_comments_are_previewed_and_require_exact_fingerprint(self):
        from rds_hosts import HostError
        from rds_jira import add_comment
        adf = {'type': 'doc', 'version': 1, 'content': []}
        preview = add_comment(SITE, 'DC-100001', adf, self.replay)
        self.assertEqual(preview['body'], {'body': adf})
        self.assertFalse(self.replay.calls)
        with self.assertRaisesRegex(HostError, 'RDS708'):
            add_comment(SITE, 'DC-100001', adf, self.replay, write=True, fingerprint='different')
        self.assertFalse(self.replay.calls)
        self.assertTrue(add_comment(SITE, 'DC-100001', adf, self.replay, write=True,
                                    fingerprint=preview['fingerprint'])['written'])
        self.assertEqual(self.replay.calls, [('POST', 'issue/DC-100001/comment', {'body': adf})])


class TransportTests(unittest.TestCase):
    def test_missing_credential_diagnostic_names_only_variable(self):
        from rds_hosts import HostError
        from rds_jira import Jira
        with patch.dict(os.environ, {'RDS_JIRA_SITE': SITE, 'RDS_JIRA_EMAIL': 'private'}, clear=True):
            with self.assertRaisesRegex(HostError, '^RDS709: RDS_JIRA_API_TOKEN$'):
                Jira(lambda *args: self.fail('unexpected request'))

    def test_retry_after_is_honoured_and_bounded(self):
        from rds_hosts import Client, HostError
        replies = iter([(429, {'retry-after': '2'}, {}), (503, {'Retry-After': '1'}, {}), (200, {}, {'ok': True})])
        sleeps = []
        client = Client(SITE, {}, lambda *args: next(replies), sleep=sleeps.append)
        self.assertEqual(client.request('GET', '/test'), {'ok': True})
        self.assertEqual(sleeps, [2, 1])
        sleeps.clear()
        client = Client(SITE, {}, lambda *args: (429, {'Retry-After': '300'}, {}), sleep=sleeps.append)
        with self.assertRaisesRegex(HostError, 'RDS700'):
            client.request('GET', '/test')
        self.assertEqual(sleeps, [])
