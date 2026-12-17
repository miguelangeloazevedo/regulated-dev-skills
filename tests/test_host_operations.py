"""Exercise host operations without contacting a host."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import rds_graph
import rds_jira
import rds_notion
from rds_hosts import HostError, digest

PAGE = '00000000-0000-0000-0000-000000000001'
# This fictional host is used only by the injected transport.
SITE = 'https://' + '.'.join(('example', 'atlassian', 'net'))
FIXTURES = Path(__file__).parent / 'fixtures' / 'host-operations'


def fixture(name):
    return json.loads((FIXTURES / (name + '.json')).read_text(encoding='utf-8'))


class Replay:
    def __init__(self, *steps):
        self.steps = list(steps)
        self.calls = []

    def __call__(self, method, url, headers, body):
        parts = urlsplit(url)
        self.calls.append((method, parts.path, parse_qs(parts.query), body))
        expected_method, expected_path, response = self.steps.pop(0)
        assert (method, parts.path) == (expected_method, expected_path), self.calls[-1]
        if type(response) is int:
            return response, {}, None
        return 200, {}, response


class HostOperations(unittest.TestCase):
    def setUp(self):
        env = patch.dict('os.environ', {'RDS_NOTION_TOKEN': 'synthetic', 'RDS_JIRA_SITE': SITE,
                                        'RDS_JIRA_BEARER': '', 'RDS_JIRA_EMAIL': 'a@example.invalid',
                                        'RDS_JIRA_API_TOKEN': 'synthetic'}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def assert_code(self, code, function, *args, **kwargs):
        with self.assertRaises(HostError) as error:
            function(*args, **kwargs)
        self.assertEqual(error.exception.code, code)

    def test_activity_reports_only_visible_page_metadata(self):
        read = Replay(('GET', '/v1/pages/' + PAGE, fixture('notion')['page']))
        activity = rds_notion.page_activity(PAGE, read)
        self.assertFalse(activity['edit_history'])
        self.assertFalse(activity['in_trash'])
        self.assertEqual(activity['last_edited_by']['object'], 'user')
        self.assertFalse(read.steps)

    def test_fingerprint_canonical_children_and_opaque_pagination(self):
        data = fixture('notion')
        path = '/v1/blocks/' + PAGE + '/children'
        child = '/v1/blocks/' + data['first']['results'][0]['id'] + '/children'
        expected = [{'type': 'toggle', 'text': 'Instructions', 'children': [
            {'type': 'paragraph', 'text': 'First', 'children': []}]},
            {'type': 'paragraph', 'text': 'Second', 'children': []}]
        second_version = fixture('notion')
        second_version['nested']['results'][0]['id'] = 'f' * 32
        for variant in (data, second_version):
            variant['nested']['results'][0]['paragraph']['rich_text'][0]['annotations'] = {'bold': variant is data}
            replay = Replay(('GET', '/v1/pages/' + PAGE, variant['page']), ('GET', path, variant['first']),
                            ('GET', child, variant['nested']), ('GET', path, variant['second']),
                            ('GET', '/v1/pages/' + PAGE, variant['page']))
            self.assertEqual(rds_notion.fingerprint(PAGE, replay)['fingerprint'], digest(expected))
            self.assertEqual(replay.calls[3][2], {'page_size': ['100'], 'start_cursor': ['opaque+/=']})
            self.assertFalse(replay.steps)

    def test_fingerprint_refuses_malformed_paging_repeats_and_changes(self):
        data = fixture('notion')
        root = '/v1/blocks/' + PAGE + '/children'
        page = ('GET', '/v1/pages/' + PAGE, data['page'])
        empty = dict(results=[], has_more=False, next_cursor=None)
        cases = [('RDS720', [('GET', root, {'results': []})]),
                 ('RDS720', [('GET', root, dict(empty, has_more=True, next_cursor='same'))] * 2),
                 ('RDS720', [('GET', root, dict(empty, results=data['second']['results'] * 2))]),
                 ('RDS721', [('GET', root, empty),
                             ('GET', page[1], dict(data['page'], last_edited_time='2026-07-02T10:00:00Z'))])]
        for code, steps in cases:
            with self.subTest(steps=steps):
                replay = Replay(page, *steps)
                self.assert_code(code, rds_notion.fingerprint, PAGE, replay)
                self.assertFalse(replay.steps)

    def test_fingerprint_enforces_tree_budgets(self):
        page = fixture('notion')['page']
        block = fixture('notion')['second']['results'][0]
        for limit in ('depth', 'blocks', 'pages'):
            with self.subTest(limit=limit):
                calls = []

                def replay(method, url, headers, body):
                    if '/pages/' in url:
                        return 200, {}, page
                    calls.append(url)
                    n = len(calls)
                    count = 100 if limit == 'blocks' else 1 if limit == 'depth' else 0
                    return 200, {}, {'results': [dict(block, id=f'{n * 100 + i:032x}',
                                                     has_children=limit == 'depth' or (limit == 'blocks' and n == 1 and i == 0))
                                                for i in range(count)],
                                     'has_more': limit != 'depth' and n <= 50,
                                     'next_cursor': str(n) if limit != 'depth' and n <= 50 else None}

                self.assert_code('RDS720', rds_notion.fingerprint, PAGE, replay)
                self.assertEqual(len(calls), {'depth': 8, 'pages': 50, 'blocks': 51}[limit])

    def test_draft_writers_require_exact_preview_and_read_back(self):
        paragraph = 'x' * 2001
        notion_mapping = {'draft_fields': {'body': 'Draft'}, 'draft_state': {'field': 'Draft state', 'value': 'Proposed'},
                          'draft_fingerprint': 'Draft hash'}
        jira_mapping = {'draft_fields': {'body': 'customfield_12345'}}
        cases = [(rds_notion.update_draft_fields, (PAGE,), notion_mapping, 'PATCH', '/v1/pages/' + PAGE, 'properties'),
                 (rds_jira.update_draft_fields, (SITE, 'SPEC-1'), jira_mapping, 'PUT', '/rest/api/3/issue/SPEC-1', 'fields')]
        for function, args, mapping, method, path, key in cases:
            preview = function(*args, {'body': paragraph}, mapping, Replay())
            values = preview['body'][key]
            if key == 'properties':
                self.assertEqual([len(part['text']['content']) for part in values['Draft']['rich_text']], [2000, 1])
                self.assertEqual(values['Draft state'], {'select': {'name': 'Proposed'}})
                self.assertEqual(len(values['Draft hash']['rich_text'][0]['text']['content']), 64)
            else:
                self.assertEqual(values['customfield_12345']['type'], 'doc')
            self.assert_code('RDS708', function, *args, {'body': 'changed'}, mapping, Replay(),
                             write=True, fingerprint=preview['fingerprint'])
            replay = Replay((method, path, 204 if key == 'fields' else {}),
                            ('GET', path, fixture('jira')['issue'] if key == 'fields' else {key: values}))
            if key == 'fields':
                values_in_fixture = {'body': 'Draft inspection note'}
                preview = function(*args, values_in_fixture, mapping, Replay())
            else:
                values_in_fixture = {'body': paragraph}
                replay.steps.insert(0, ('GET', path, {key: {
                    field: {'id': f'prop-{index}', 'type': next(iter(value)), **value}
                    for index, (field, value) in enumerate(values.items())}}))
            result = function(*args, values_in_fixture, mapping, replay, write=True, fingerprint=preview['fingerprint'])
            self.assertTrue(result['written'])
            self.assertIn('not reviewed, approved or authorised', result['ceiling'])
            self.assertEqual(next(call[3] for call in replay.calls if call[0] == method), preview['body'])
            self.assertFalse(replay.steps)
            if key == 'properties':
                replay = Replay(('GET', path, {key: {field: {'id': f'prop-{index}', 'type': next(iter(value)), **value}
                                                     for index, (field, value) in enumerate(values.items())}}),
                                (method, path, {}), ('GET', path, {key: {}}))
            else:
                replay = Replay((method, path, {}), ('GET', path, {key: {}}))
            self.assert_code('RDS729', function, *args, values_in_fixture, mapping, replay,
                             write=True, fingerprint=preview['fingerprint'])

    def test_notion_draft_refuses_property_alias_of_protected_field_before_write(self):
        path = '/v1/pages/' + PAGE
        mapping = {'draft_fields': {'body': 'Draft'}, 'content_fields': ['abc%3D']}
        preview = rds_notion.update_draft_fields(PAGE, {'body': 'Text'}, mapping, Replay())
        replay = Replay(('GET', path, {'properties': {'Draft': {'id': 'abc%3D', 'type': 'rich_text'}}}))
        self.assert_code('RDS728', rds_notion.update_draft_fields, PAGE, {'body': 'Text'}, mapping, replay,
                         write=True, fingerprint=preview['fingerprint'])
        self.assertFalse(replay.steps)

    def test_draft_protected_fields_and_unknown_values_are_refused(self):
        protected = [('status_property', 'State'), ('content_fields', ['State']), ('relations', {'State': 'affects'}),
                     ('document_register', {'fields': {'approved_by': 'State'}})]
        for key, value in protected:
            self.assert_code('RDS728', rds_notion.update_draft_fields, PAGE, {'body': 'Text'},
                             {'draft_fields': {'body': 'State'}, key: value}, Replay())
        for mapping in ({'approval': {'approvers_field': 'customfield_12345'}},
                        {'change_request': {'approval_steps': [{'approvers_field': 'customfield_12345'}]}},
                        {'content_fields': ['Draft summary']}):
            self.assert_code('RDS728', rds_jira.update_draft_fields, SITE, 'SPEC-1', {'body': 'Text'},
                             dict(mapping, draft_fields={'body': 'customfield_12345'}), Replay())
        self.assert_code('RDS728', rds_jira.update_draft_fields, SITE, 'SPEC-1', {'body': 'Text'},
                         {'draft_fields': {'body': 'issuelinks'}}, Replay())
        self.assert_code('RDS728', rds_notion.update_draft_fields, PAGE, {'other': 'Text'},
                         {'draft_fields': {'body': 'Draft'}}, Replay())

    def test_notion_register_baseline_round_trip_and_drift(self):
        data = fixture('notion')
        page_path = '/v1/pages/' + PAGE
        root = '/v1/blocks/' + PAGE + '/children'
        blocks = dict(data['second'], results=[])
        mapping = {'document_register': {'data_source_id': PAGE, 'approved_statuses': ['Approved'],
                                         'effective_statuses': ['In effect'], 'fields': dict(zip(
            ('document_id', 'title', 'revision', 'status', 'owner', 'approved_by', 'approved_at',
             'effective_date', 'approved_fingerprint'),
            ('Document', 'Name', 'Revision', 'State', 'Owner', 'Reviewer', 'Approved', 'Effective', 'Hash')))}}
        chain = [('GET', page_path, data['page']), ('GET', root, blocks), ('GET', page_path, data['page'])]
        query = ('POST', '/v1/data_sources/' + PAGE + '/query', data['query'])
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory).resolve()
            saved = rds_notion.baseline(PAGE, 'SPEC-1', '1', out, Replay(*chain))
            target = out / 'SPEC-1--1.page-baseline.json'
            self.assertEqual(json.loads(target.read_text())['fingerprint'], saved['fingerprint'])
            self.assert_code('RDS727', rds_notion.baseline, PAGE, 'SPEC-1', '1', out, Replay())
            self.assert_code('RDS727', rds_notion.baseline, PAGE, '../SPEC-1', '1', out, Replay())
            props = data['query']['results'][0]['properties']
            props['Hash']['rich_text'] = [{'plain_text': saved['fingerprint']}]
            result = rds_notion.check_register(mapping, Replay(query, *chain), baselines=out)
            self.assertTrue(result['passed'])
            self.assertTrue(result['complete'])
            self.assertEqual(result['rows'][0]['baseline_fingerprint'], saved['fingerprint'])
            changed = list(chain)
            changed[1] = ('GET', root, data['second'])
            result = rds_notion.check_register(mapping, Replay(query, *changed), baselines=out)
            self.assertEqual({gap['code'] for gap in result['gaps']}, {'RDS725', 'RDS727'})
            target.write_bytes(b' ' * (1024 * 1024 + 1))
            result = rds_notion.check_register(mapping, Replay(query, *chain), baselines=out)
            self.assertEqual([gap['code'] for gap in result['gaps']], ['RDS727'])
            target.unlink()
            target.symlink_to(out / 'missing')
            result = rds_notion.check_register(mapping, Replay(query, *chain), baselines=out)
            self.assertEqual([gap['code'] for gap in result['gaps']], ['RDS727'])

    def test_jira_register_checks_fields_dates_duplicate_effective_and_owner(self):
        data = fixture('jira')['search']
        base = data['issues'][0]
        fields = base['fields']
        mapping = {'document_register': {'jql': 'project = DOC', 'content_fields': ['description'],
                                         'approved_statuses': ['Approved'], 'effective_statuses': ['In effect'],
                                         'fields': dict(zip(
            ('document_id', 'title', 'revision', 'status', 'owner', 'approved_by', 'approved_at',
             'effective_date', 'approved_fingerprint'), ('customfield_10100', 'summary', 'customfield_10101',
             'status', 'customfield_10102', 'customfield_10103', 'customfield_10104', 'customfield_10105',
             'customfield_10106')))}}
        self.assert_code('RDS722', rds_jira.check_register, {}, Replay())
        fields['customfield_10103'] = fields['customfield_10102']
        fields['customfield_10105'] = '2026-05-10'
        data['issues'] += [dict(base, key='SPEC-2', fields=dict(fields, summary=None, customfield_10104=None)),
                           dict(base, key='SPEC-3', fields=dict(fields, customfield_10101='2'))]
        search = ('POST', '/rest/api/3/search/jql', data)
        report = rds_jira.check_register(mapping, Replay(search))
        self.assertTrue(report['complete'])
        self.assertFalse(report['passed'])
        self.assertEqual({f['code'] for f in report['gaps']},
                         {'RDS723', 'RDS724', 'RDS725', 'RDS726'})
        self.assertTrue(all(f['severity'] == 'info' for f in report['gaps'] if f['code'] == 'RDS726'))
        self.assertIn('duplicate', str(report['gaps']))
        self.assertIn('more than one effective', str(report['gaps']))
        self.assertIn('precedes', str(report['gaps']))
        self.assertIn('approver or approval date', str(report['gaps']))
        fields['customfield_10105'] = '2026-06-02'
        fields['customfield_10106'] = report['rows'][0]['live_fingerprint']
        data['issues'] = [base]
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory).resolve()
            saved = out / 'SPEC-1--1.issue-baseline.json'
            saved.write_text(json.dumps({'format': 'rds-issue-baseline/1', 'issue_key': 'SPEC-1',
                'site': SITE, 'document_id': 'SPEC-1', 'revision': '1', 'fingerprint': fields['customfield_10106'],
                'read_at': '2026-07-01T10:00:00Z'}))
            self.assertTrue(rds_jira.check_register(mapping, Replay(search), baselines=out)['passed'])
        incomplete = rds_jira.check_register(mapping, Replay(('POST', search[1], dict(data, isLast=False))))
        self.assertFalse(incomplete['complete'])
        self.assertEqual(incomplete['gaps'][0]['code'], 'RDS701')

    def test_github_reads_default_branch_tree_and_selected_blob(self):
        import rds_ghread
        data = fixture('github')
        calls = []

        def run(args):
            calls.append(args[-1])
            return json.dumps(data[['repo', 'tree', 'blob'][len(calls) - 1]])

        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory).resolve()
            result = rds_ghread.materialise('fictional/instruments', out, ['src/*.txt'], run)
            self.assertTrue(result['complete'])
            self.assertEqual(result['ref'], 'main')
            self.assertEqual((out / 'src/check.txt').read_bytes(), b'check\n')
            self.assertEqual(calls, ['repos/fictional/instruments', 'repos/fictional/instruments/git/trees/main?recursive=1',
                                     'repos/fictional/instruments/git/blobs/' + 'c' * 40])
            self.assert_code('RDS733', rds_ghread.materialise, 'fictional/instruments@main', out, runner=run)

    def test_github_refuses_partial_tree_blob_and_unsafe_paths(self):
        import rds_ghread
        data = fixture('github')
        entry = data['tree']['tree'][1]
        variants = [('RDS731', dict(data['tree'], truncated=True), data['blob']),
                    ('RDS733', dict(data['tree'], tree=[dict(entry, path='../wrong')]), data['blob']),
                    ('RDS733', dict(data['tree'], tree=[dict(entry, mode='120000')]), data['blob']),
                    ('RDS733', dict(data['tree'], tree=[entry, dict(entry, path='SRC/CHECK.TXT')]), data['blob']),
                    ('RDS732', dict(data['tree'], tree=[dict(entry, size=1024 * 1024 + 1)]), data['blob']),
                    ('RDS732', data['tree'], dict(data['blob'], content='invalid?'))]
        for code, tree, blob in variants:
            with self.subTest(code=code, tree=tree), tempfile.TemporaryDirectory() as directory:
                out = Path(directory).resolve()
                values = iter([tree, blob])
                report = rds_ghread.materialise('fictional/instruments@feature/a', out,
                                               runner=lambda argv: json.dumps(next(values)))
                self.assertEqual(report['gaps'][0]['code'], code)
                self.assertFalse(report['complete'])
                self.assertFalse(list(out.iterdir()))

    def test_github_issue_snapshot_loads_into_graph(self):
        import rds_ghread
        data = fixture('github')['issues']
        calls = []

        def run(args):
            calls.append(args)
            return json.dumps(data)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'snapshot.json'
            result = rds_ghread.issues('fictional/instruments', 'needs review', path, runner=run)
            graph = rds_graph.load_snapshot(path)
            self.assertTrue(graph.complete)
            self.assertEqual(set(graph.records), {'fictional/instruments#1', 'fictional/instruments#3'})
            self.assertEqual(graph.records['fictional/instruments#3']['host_status'], 'closed')
            self.assertEqual(graph.records['fictional/instruments#1']['type'], 'req')
            self.assertNotIn('approval', graph.records['fictional/instruments#3'])
            self.assertEqual(result['source']['approval_evidence_level'], 0)
            self.assertIn('--paginate', calls[0])
            self.assertIn('--slurp', calls[0])
            self.assertIn('labels=needs+review', calls[0][-1])

    def test_github_issue_snapshot_flags_broken_pagination_and_runner_errors(self):
        import rds_ghread
        from subprocess import CalledProcessError

        def fail(argv):
            raise CalledProcessError(1, argv, stderr='must not surface')

        issues = fixture('github')['issues']
        for code, runner in (('RDS730', fail), ('RDS734', lambda argv: json.dumps(issues + [issues[0]])),
                             ('RDS734', lambda argv: '[]')):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'snapshot.json'
                report = rds_ghread.issues('fictional/instruments', 'review', path, runner=runner)
                self.assertFalse(rds_graph.load_snapshot(path).complete)
                self.assertEqual(report['gaps'][0]['code'], code)
                self.assertNotIn('must not surface', str(report))
        self.assert_code('RDS735', rds_ghread.issues, 'fictional/../bad', 'review', 'unused', runner=fail)

    def test_register_cli_writes_csv_and_json_without_reporting_pass_for_partial_read(self):
        from contextlib import redirect_stderr, redirect_stdout
        import csv
        from io import StringIO
        import rds_register

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'mapping.json'
            path.write_text('{}')
            target = Path(directory) / 'register.csv'
            output, errors = StringIO(), StringIO()
            report = {'complete': False, 'passed': False, 'ceiling': rds_register.CEILING,
                      'rows': [{'object': 'SPEC-1', 'title': '=unsafe'}],
                      'gaps': [{'code': 'RDS701', 'detail': 'register search: incomplete', 'severity': 'error'}]}
            with patch.object(rds_jira, 'check_register', return_value=report) as check, redirect_stdout(output), redirect_stderr(errors):
                status = rds_jira.main(['check-register', str(path), '--json', '--csv', str(target)])
            self.assertEqual(status, 1)
            check.assert_called_once_with({}, baselines=None)
            self.assertFalse(json.loads(output.getvalue())['complete'])
            self.assertIn('RDS701', errors.getvalue())
            with target.open(newline='') as handle:
                self.assertEqual(list(csv.DictReader(handle))[0]['title'], "'=unsafe")
