"""Change impact checks with local and synthetic inputs only."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))


class ImpactTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.example = ROOT / 'examples/infusion-rate-check'

    def cli(self, *args, **kwargs):
        import rds_impact
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            status = rds_impact.main(list(map(str, args)), **kwargs)
        return status, out.getvalue(), err.getvalue()

    def analyse(self, *args, example=None, **kwargs):
        example = example or self.example
        status, out, err = self.cli('analyse', '--records-dir', example / 'quality', '--roles',
                                    example / 'quality/roles.yml', '--json', *args, **kwargs)
        self.assertIn(status, (0, 1), err)
        return json.loads(out)

    def git(self, *args):
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        return subprocess.run(['git', '-c', 'user.name=Fictional', '-c', 'user.email=test@example.invalid',
                               *args], cwd=self.root, env=env, text=True, capture_output=True, check=True).stdout.strip()


class Impact(ImpactTestCase):
    def test_examples_supply_direction_risk_and_verification(self):
        report = self.analyse('--records', 'SW-1', '--scan-tests', ROOT / 'tests/fixtures/testscan',
                              '--project', self.example / 'AGENTS.md')
        self.assertEqual(list(report)[:12], ['direct', 'suspect', 'indirect', 'reverify', 'risk', 'soup',
                                             'stale_approvals', 'released', 'untraced', 'product_data',
                                             'regulatory_questions', 'unassessable'])
        self.assertEqual({row['direction'] for row in report['suspect']}, {'up', 'down'})
        self.assertEqual(report['risk']['safety_class'], 'B')
        self.assertIn('HAZ-1', report['risk']['records'])
        self.assertEqual(report['risk']['clauses']['IEC 62304 7.4.3'], 'review')
        self.assertIn('TC-1', {row['id'] for row in report['reverify']})
        self.assertTrue(all(row['answer'] == '' for row in report['regulatory_questions']))
        minimal = self.analyse('--records', 'SW-1', example=ROOT / 'examples/minimal-release')
        self.assertEqual(minimal['stale_approvals']['records'], ['SW-1'])
        self.assertEqual(minimal['risk']['clauses']['IEC 62304 7.4.2'], 'class not set')

    def test_note_renders_sections_as_tables_for_people(self):
        import rds_impact
        import rds_notes
        report = self.analyse('--records', 'SW-1', '--project', self.example / 'AGENTS.md')
        note = rds_impact.render_note(report)
        self.assertNotIn('{"', note)
        self.assertIn('## 2. Suspect links (distance 1)', note)
        self.assertIn('| Record | Direct | Direction | Distance | Via |', note)
        self.assertIn('| SPEC-1 | SW-1 | down | 1 | specifies |', note)
        self.assertIn('| Safety class | B |', note)
        self.assertIn('| Recorded CR approval |', note)
        self.assertIn('## 6. SOUP\n\nNone listed.', note)
        body = rds_notes.jira_body(dict(report), None)['body']
        tables = [node for node in body['content'] if node['type'] == 'table']
        self.assertGreaterEqual(len(tables), 6)
        texts = [part['text'] for node in body['content'] if node['type'] == 'paragraph'
                 for part in node.get('content', [])]
        self.assertFalse([text for text in texts if text.startswith('{')], texts)

    def test_changed_test_files_are_read_only_on_request(self):
        shutil.copytree(self.example / 'quality', self.root / 'quality')
        (self.root / 'test_rate.py').write_text('def test_rate():\n    pass\n', encoding='utf-8')
        (self.root / 'rate.py').write_text('value = 0\n', encoding='utf-8')
        self.git('init', '-q')
        self.git('add', '.')
        self.git('commit', '-qm', 'Baseline')
        (self.root / 'test_rate.py').write_text('def test_rate():\n    """SW-1"""\n', encoding='utf-8')
        # A product file whose helper happens to be named test_* is still read as a whole.
        (self.root / 'rate.py').write_text('def test_connection():\n    pass\n\n# SW-2\nvalue = 1\n',
                                           encoding='utf-8')
        self.git('commit', '-qam', 'Change')
        plain = self.analyse('--range', 'HEAD~1..HEAD', '--repo-root', self.root, example=self.root)
        self.assertEqual({row['id'] for row in plain['direct']}, {'SW-2'})
        self.assertEqual(plain['untraced'], ['test_rate.py'])
        asked = self.analyse('--range', 'HEAD~1..HEAD', '--repo-root', self.root, '--scan-tests', self.root,
                             example=self.root)
        self.assertEqual({row['id'] for row in asked['direct']}, {'SW-1', 'SW-2'})
        self.assertEqual(asked['untraced'], [])

    def test_product_data_renders_literally_and_independently_of_key_order(self):
        import rds_impact
        data = json.loads((ROOT / 'tests/fixtures/snapshots/design-control.json').read_text(encoding='utf-8'))
        record = data['records'][0]
        values = {'kind': 'product_data', 'key': '<del>not</del> approved &copy; [label](https://example.invalid) *x*',
                  'url': 'https://example.invalid/product/7'}
        reports = []
        for order in (('kind', 'key', 'url'), ('url', 'key', 'kind')):
            record['external_refs'] = [{name: values[name] for name in order}]
            path = self.root / ('-'.join(order) + '.json')
            path.write_text(json.dumps(data), encoding='utf-8')
            status, out, err = self.cli('analyse', '--snapshot', path, '--records', record['id'], '--json')
            self.assertIn(status, (0, 1), err)
            reports.append(json.loads(out))
        self.assertTrue(reports[0]['product_data'])
        notes = [rds_impact.render_note(report) for report in reports]
        self.assertEqual(notes[0], notes[1])
        self.assertEqual(reports[0]['fingerprint'], reports[1]['fingerprint'])
        self.assertNotIn('<del>', notes[0])
        self.assertIn('\\<del\\>not\\</del\\> approved \\&copy; \\[label\\](https://example.invalid) \\*x\\*',
                      notes[0])

    def test_capped_walk_is_reported_as_unassessable(self):
        report = self.analyse('--records', 'SW-1', '--depth', '1')
        self.assertFalse(report['indirect'])
        self.assertIn('RDS821', {row['code'] for row in report['unassessable']})

    def test_range_maps_both_trees_and_reports_dependencies_and_release(self):
        shutil.copytree(self.example / 'quality', self.root / 'quality')
        example = self.root
        baseline = self.root / 'quality/records/bl'
        baseline.mkdir()
        (baseline / 'BL-1.md').write_text('---\nid: BL-1\ntype: bl\ntitle: Baseline\nstatus: approved\n'
                                          'records: [SW-1]\n---\n', encoding='utf-8')
        soup = self.root / 'quality/records/soup'
        soup.mkdir()
        (soup / 'SOUP-1.md').write_text('---\nid: SOUP-1\ntype: soup\ntitle: Existing package\nstatus: draft\n'
                                       'authored_by: Fictional\npackage: existing-package\n---\n\n'
                                       '## Item\nExisting package.\n\n## Requirements\nFictional.\n\n'
                                       '## Anomaly list\nNot yet assessed.\n', encoding='utf-8')
        (self.root / 'requirements.txt').write_text('existing-package==1.0\n', encoding='utf-8')
        (self.root / 'mapped.py').write_text('# SW-2\n', encoding='utf-8')
        self.git('init', '-q')
        self.git('add', '.')
        self.git('commit', '-qm', 'Baseline')
        record = self.root / 'quality/records/sw/SW-1.md'
        record.write_text(record.read_text() + '\nChanged acceptance wording.\n', encoding='utf-8')
        (self.root / 'mapped.py').unlink()
        (self.root / 'configured.py').write_text('value = 1\n', encoding='utf-8')
        (self.root / 'orphan.py').write_text('value = 2\n', encoding='utf-8')
        (self.root / 'test_broken.py').write_text('def broken(\n', encoding='utf-8')
        (self.root / 'requirements.txt').write_text('existing-package==2.0\nfictional-dependency==1.0\n', encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-qm', 'Change')
        mapping = self.root / 'map.yaml'
        mapping.write_text('"configured.py": [SPEC-1]\n', encoding='utf-8')
        report = self.analyse('--range', 'HEAD~1..HEAD', '--repo-root', self.root, '--code-map', mapping,
                              '--scan-tests', self.root, example=example)
        direct = {row['id']: row for row in report['direct']}
        self.assertEqual(set(direct), {'SW-1', 'SW-2', 'SPEC-1', 'SOUP-1'})
        self.assertEqual(report['soup'][0]['records'], ['SOUP-1'])
        self.assertIn('Acceptance criteria', direct['SW-1']['body_sections'])
        self.assertIn('orphan.py', report['untraced'])
        self.assertIn('RDS822', {row['code'] for row in report['unassessable']})
        self.assertEqual(report['soup'][0]['unmatched_dependencies'], ['fictional-dependency'])
        self.assertEqual(report['released'][0]['id'], 'BL-1')
        self.assertEqual(report['reverify'][0]['results'][0]['current'], False)

    def test_dependency_extraction_compares_common_manifest_shapes(self):
        from rds_impact import MANIFESTS, dependencies

        examples = {
            'requirements-dev.txt': ('New_Widget[fast]==1\n', 'new-widget'),
            'pyproject.toml': ('[project]\ndependencies = [\n  "new_widget[fast]>=1", # widget\n]\n', 'new-widget'),
            'poetry.lock': ('[[package]]\nname = "new-widget"\n', 'new-widget'),
            'package.json': ('{"dependencies":{"new-widget":"1"}}', 'new-widget'),
            'package-lock.json': ('{"packages":{"node_modules/@fiction/widget":{}}}', '@fiction/widget'),
            'pnpm-lock.yaml': ("packages:\n  '@fiction/widget@1.2.3':\n    resolution: {}\n", '@fiction/widget'),
            'yarn.lock': ('# yarn lockfile v1\nnew-widget@^1.0:\n  version "1.1"\n', 'new-widget'),
            'go.mod': ('require (\n  example.invalid/widget v1.2.3\n)\n', 'example.invalid/widget'),
            'go.sum': ('example.invalid/widget v1.2.3 h1:fiction\n', 'example.invalid/widget'),
            'Cargo.toml': ('[dependencies]\nnew-widget = { version = "1" }\n', 'new-widget'),
            'Cargo.lock': ('[[package]]\nname = "new-widget"\n', 'new-widget'),
            'pom.xml': ('<project><dependency><groupId>fiction</groupId><artifactId>widget</artifactId></dependency></project>', 'fiction:widget'),
            'build.gradle.kts': ('dependencies {\n  implementation("fiction:widget:1")\n}', 'fiction:widget'),
            'app.csproj': ('<Project><PackageReference Include="New.Widget" /></Project>', 'New.Widget'),
            'packages.lock.json': ('{"dependencies":{"net8.0":{"New.Widget":{}}}}', 'New.Widget'),
            'Gemfile.lock': ('GEM\n  specs:\n    new-widget (1.0)\n', 'new-widget'),
            'composer.lock': ('{"packages":[{"name":"fiction/widget"}]}', 'fiction/widget'),
        }
        self.assertEqual(len(examples), len(MANIFESTS))
        for path, (content, name) in examples.items():
            with self.subTest(path=path):
                self.assertEqual(dependencies(path, content), {name})

    def test_fingerprint_changes_with_record_and_note_is_exclusive(self):
        shutil.copytree(self.example / 'quality', self.root / 'quality')
        note = self.root / 'impact.md'
        csv = self.root / 'impact.csv'
        args = ('--records', 'SW-1')
        one = self.analyse(*args, '--note', note, '--csv', csv, '--csv-excel', example=self.root)
        two = self.analyse(*args, example=self.root)
        self.assertEqual(one['fingerprint'], two['fingerprint'])
        self.assertTrue(csv.read_bytes().startswith(b'\xef\xbb\xbf'))
        self.assertIn('draft analysis for human review', note.read_text())
        self.assertIn('RDS823', self.cli('analyse', '--records-dir', self.root / 'quality', *args, '--note', note)[2])
        record = self.root / 'quality/records/sw/SW-1.md'
        record.write_text(record.read_text() + '\nChanged wording.\n', encoding='utf-8')
        self.assertNotEqual(one['fingerprint'], self.analyse(*args, example=self.root)['fingerprint'])

    def test_invalid_inputs_are_refused(self):
        status, _, error = self.cli('analyse', '--records-dir', self.example / 'quality', '--records', 'SW-1',
                                    '--depth', '-1')
        self.assertEqual(status, 2)
        self.assertIn('RDS820', error)

    def test_jira_reader_snapshot_supplies_scope_and_fails_closed_when_partial(self):
        from test_jira_reader import ENV, Replay
        from rds_hosts import load_mapping, write_snapshot
        from rds_jira import Jira, prepare_mapping

        mapping = prepare_mapping(load_mapping(ROOT / 'tests/fixtures/jira/mapping.json'))
        for partial in (False, True):
            with self.subTest(partial=partial):
                replay = Replay()
                if partial:
                    replay.data['POST search/jql:next / 2'] = [403, {}]
                directory = self.root / str(partial)
                with patch.dict(os.environ, ENV, clear=True):
                    write_snapshot(Jira(replay).snapshot(mapping), directory)
                status, out, err = self.cli('analyse', '--snapshot', directory / 'snapshot.json', '--cr',
                                            'DC-100008', '--records', 'DC-100001', '--json')
                self.assertIn(status, (0, 1), err)
                report = json.loads(out)
                scope = report['stale_approvals']
                if partial:
                    self.assertEqual(status, 1)
                    self.assertFalse(report['complete'])
                    self.assertIsNone(scope['out_of_scope'])
                else:
                    self.assertTrue(scope['recorded_cr_approval'])
                    self.assertEqual(scope['affects'], ['DC-100003'])
                    self.assertEqual(scope['out_of_scope'], ['DC-100001'])
                    self.assertEqual([row['id'] for row in report['direct'] if row['from_cr']], ['DC-100003'])


class Notes(ImpactTestCase):
    targets = ('jira:DC-100008', 'notion:12345678-1234-1234-1234-123456789012', 'github:fiction/device#1')

    def setUp(self):
        super().setUp()
        from test_jira_reader import ENV
        env = patch.dict(os.environ, dict(ENV, RDS_NOTION_TOKEN='fixture-token'), clear=True)
        env.start()
        self.addCleanup(env.stop)

    def write(self, target, *args, **kwargs):
        status, out, err = self.cli('write', '--to', target, '--records-dir', self.example / 'quality',
                                    '--roles', self.example / 'quality/roles.yml', '--records', 'SW-1',
                                    '--depth', '2', *args, **kwargs)
        # A capped analysis may still be shared as an explicitly partial draft.
        return status, json.loads(out) if out else None, err

    def test_file_writer_preview_gate_and_exclusive_write(self):
        target = 'file:' + str(self.root)
        status, preview, error = self.write(target)
        self.assertEqual(status, 0, error)
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertIn('RDS824', self.write(target, '--write', '--fingerprint', 'wrong')[2])
        status, result, error = self.write(target, '--write', '--fingerprint', preview['fingerprint'])
        self.assertEqual(status, 0, error)
        self.assertTrue(result['written'])
        fp = preview['analysis_fingerprint']
        self.assertEqual((self.root / f'impact-{fp[:12]}.md').read_text(), preview['body']['markdown'])
        self.assertEqual(json.loads((self.root / f'impact-{fp[:12]}.json').read_text()), preview['body']['report'])
        self.assertIn('RDS823', self.write(target, '--write', '--fingerprint', preview['fingerprint'])[2])

    def test_every_comment_writer_pages_deduplicates_and_verifies(self):
        from test_jira_reader import SITE
        previous = 'a' * 64
        for target in self.targets:
            with self.subTest(target=target):
                kind, obj = target.split(':', 1)
                remote = NoteReplay(kind, obj, previous)
                inject = dict(transport=remote.http, gh_runner=remote.gh)
                status, preview, err = self.write(target, **inject)
                self.assertEqual(status, 0, err)
                self.assertFalse(remote.writes)
                self.assertEqual(preview['previous_fingerprint'], previous)
                self.assertIn('RDS824', self.write(target, '--write', '--fingerprint', 'wrong', **inject)[2])
                self.assertFalse(remote.writes)
                status, result, err = self.write(target, '--write', '--fingerprint', preview['fingerprint'], **inject)
                self.assertEqual(status, 0, err)
                self.assertTrue(result['written'])
                self.assertEqual(remote.writes, [preview['body']])
                self.assertTrue(remote.read_back)
                if kind == 'jira':
                    self.assertEqual(preview['site'], SITE)
                    prop = preview['body']['properties'][0]
                    self.assertEqual(prop['key'], 'rds.impact')
                    self.assertEqual(prop['value']['fingerprint'], preview['analysis_fingerprint'])
                elif kind == 'notion':
                    self.assertTrue(all(len(item['text']['content']) < 2000 for item in preview['body']['rich_text']))
                status, duplicate, error = self.write(target, '--write', '--fingerprint', preview['fingerprint'], **inject)
                self.assertEqual(status, 0, error)
                self.assertTrue(duplicate['deduplicated'])
                self.assertEqual(len(remote.writes), 1)

    def test_comment_writers_refuse_oversize_and_incomplete_reads(self):
        import rds_notes
        report = self.analyse('--records', 'SW-1')
        report['direct'][0]['files'] = ['x' * 225000]
        for target in self.targets:
            kind, obj = target.split(':', 1)
            with self.subTest(target=target):
                def forbidden(*args):
                    self.fail('no host read or write expected for an oversized body')
                with self.assertRaisesRegex(rds_notes.HostError, 'RDS825.*file:'):
                    rds_notes.write_note(target, report, transport=forbidden, runner=forbidden)
                remote = NoteReplay(kind, obj, 'a' * 64, broken=True)
                self.assertIn('RDS826', self.write(target, transport=remote.http, gh_runner=remote.gh)[2])
                self.assertFalse(remote.writes)

    def test_live_field_targets_use_the_existing_protection_and_read_back(self):
        for target, field, protected in [('jira-fields:DC-100008', 'customfield_12345', 'description'),
                                         ('notion-fields:' + NoteReplay.page, 'Draft note', 'Status')]:
            with self.subTest(target=target):
                kind, obj = target.split(':', 1)
                remote = NoteReplay(kind, obj, None)
                config = self.root / 'mapping.json'
                config.write_text(json.dumps({'draft_fields': {'impact_note': field}}))
                self.assertIn('RDS827', self.write(target, transport=remote.http)[2])
                args = ('--mapping', config)
                status, preview, error = self.write(target, *args, transport=remote.http)
                self.assertEqual(status, 0, error)
                self.assertFalse(remote.writes)
                self.assertIn('RDS824', self.write(target, *args, '--write', '--fingerprint', 'wrong',
                                                   transport=remote.http)[2])
                status, result, error = self.write(target, *args, '--write', '--fingerprint', preview['fingerprint'],
                                                   transport=remote.http)
                self.assertEqual(status, 0, error)
                self.assertTrue(result['written'])
                self.assertTrue(remote.read_back)
                self.assertEqual(remote.writes, [preview['body']])
                config.write_text(json.dumps({'draft_fields': {'impact_note': protected}, 'status_field': protected}))
                self.assertIn('RDS728', self.write(target, *args, transport=remote.http)[2])

    def test_invalid_comment_target_is_refused_without_a_read(self):
        self.assertIn('RDS827', self.write('github:fiction/../device#1')[2])

    def test_unconfirmed_append_is_not_reported_as_written(self):
        remote = NoteReplay('github', 'fiction/device#1', None, no_read_back=True)
        opts = dict(gh_runner=remote.gh)
        _, preview, _ = self.write('github:fiction/device#1', **opts)
        self.assertIn('RDS828', self.write('github:fiction/device#1', '--write', '--fingerprint',
                                          preview['fingerprint'], **opts)[2])
        self.assertEqual(len(remote.writes), 1)


class NoteReplay:
    page = '12345678-1234-1234-1234-123456789012'
    comment = '98765432-4321-4321-4321-210987654321'

    def __init__(self, kind, obj, previous, broken=False, no_read_back=False):
        self.kind, self.obj = kind, obj
        self.fixtures = json.loads((ROOT / 'tests/fixtures/impact/comments.json').read_text())
        if not previous:
            self.fixtures['jira'] = self.fixtures['jira'][:1]
            self.fixtures['notion'] = self.fixtures['github'] = None
        self.broken, self.no_read_back = broken, no_read_back
        self.writes, self.read_back = [], False

    def http(self, method, url, headers, body):
        from urllib.parse import parse_qs, urlsplit
        parts = urlsplit(url)
        params = parse_qs(parts.query)
        path = parts.path
        if self.broken:
            return 403, {}, {}
        if method in ('PUT', 'PATCH'):
            self.writes.append(body)
            return 200, {}, {}
        if method == 'POST':
            self.writes.append(body)
            return 201, {}, {'id': '4' if self.kind == 'jira' else self.comment}
        if self.kind == 'jira-fields':
            self.read_back = bool(self.writes)
            return 200, {}, self.writes[-1]
        if self.kind == 'notion-fields':
            if self.writes:
                self.read_back = True
                return 200, {}, self.writes[-1]
            return 200, {}, {'properties': {'Draft note': {'id': 'draft_note', 'type': 'rich_text'}}}
        if self.kind == 'jira':
            if path.endswith('/comment/4'):
                self.read_back = True
                return 200, {}, dict(self.writes[-1], id='4')
            start = int(params['startAt'][0])
            rows = list(self.fixtures['jira'])
            rows.extend(dict(note, id='4') for note in self.writes)
            return 200, {}, {'startAt': start, 'total': len(rows), 'comments': rows[start:start + 1]}
        old = self.fixtures['notion']
        if 'start_cursor' not in params:
            return 200, {}, {'results': [], 'has_more': True, 'next_cursor': 'next'}
        self.read_back |= bool(self.writes)
        rows = [*([old] if old else []), *(dict(note, id=self.comment) for note in self.writes)]
        return 200, {}, {'results': rows, 'has_more': False, 'next_cursor': None}

    def gh(self, command):
        method = command[command.index('--method') + 1]
        if method == 'POST':
            value = command[command.index('--raw-field') + 1].removeprefix('body=')
            self.writes.append({'body': value})
            return '{"id": 4}'
        if self.broken:
            return '{"bad": true}'
        endpoint = command[-1]
        if '/pulls/' in endpoint:
            return '{"number": 1}'
        if endpoint.endswith('/comments/4'):
            self.read_back = True
            return json.dumps(dict(self.writes[-1], id=4) if not self.no_read_back else {})
        old = self.fixtures['github']
        rows = [old] if old else []
        return json.dumps([[], [*rows, *(dict(note, id=4) for note in self.writes)]])
