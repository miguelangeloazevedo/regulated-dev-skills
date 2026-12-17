"""Read synthetic trails and exercise evidence handling without network access."""
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_jira_reader import ENV, Replay, fixture as jira_fixture
import test_notion_reader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import rds_audit as audit
from rds_hosts import canonical, write_snapshot
from rds_jira import Jira, prepare_mapping

EXAMPLE = ROOT / 'examples/minimal-release/quality'
GH = ROOT / 'tests/fixtures/audit-github'


def github_runner(values):
    def run(args):
        if args[0] == 'git':
            return audit.run_command(args)
        assert args[:4] == ['gh', 'api', '--method', 'GET'], args
        endpoint = args[4].split('?')[0].removeprefix('repos/example/controls/')
        return json.dumps(values[endpoint]).encode()
    return run


class Audit(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def git(self, *args, day=19):
        stamp = f'2026-10-{day:02d}T14:00:00+02:00'
        env = dict(os.environ, GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp,
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        return subprocess.check_output(['git', '-c', 'user.name=bob', '-c', 'user.email=bob@example.invalid',
                                        *args], cwd=self.root, env=env, stderr=subprocess.PIPE).decode().strip()

    def record_history(self):
        self.git('init', '-q', '-b', 'audit-fixture')
        records = self.root / 'records'
        records.mkdir()
        sw = records / 'SW-1.md'
        tr = records / 'TR-1.md'
        sw.write_bytes((EXAMPLE / 'records/sw/SW-1.md').read_bytes())
        tr.write_bytes((EXAMPLE / 'records/tr/TR-1.md').read_bytes())
        self.git('add', 'records')
        self.git('commit', '-qm', 'CR-1: Record initial revision')
        sw.write_text(sw.read_text().replace('clinician', 'operator'))
        tr.write_text(tr.read_text().replace('outcome: pass', 'outcome: fail'))
        self.git('commit', '-qam', 'fix', day=20)
        sw.write_text(sw.read_text().replace('8bdf3e', 'abcdef'))
        self.git('commit', '-qam', 'Update approval binding', day=21)
        sw.unlink()
        self.git('commit', '-qam', 'Remove requirement', day=22)
        return dict(repo=str(self.root), records=str(records), roles=str(EXAMPLE / 'roles.yml'))

    def test_git_and_standalone_record_events(self):
        trail = audit.collect(self.record_history())
        fields = {(e['record'], e['field'], e['action']) for e in trail.events}
        self.assertIn(('SW-1', 'approval', 'approve'), fields)
        self.assertIn(('SW-1', None, 'delete'), fields)
        self.assertIn(('TR-1', 'outcome', 'modify'), fields)
        history = next(e for e in trail.events if e['source'] == 'git')
        self.assertEqual(history['at_zone'], '+02:00')
        self.assertTrue(history['at'].endswith('+00:00'))
        self.assertEqual(len(trail.sources['git']['commits']), 4)

    def test_jira_snapshot_and_live_from_reader(self):
        replay = Replay()
        with patch.dict(os.environ, ENV, clear=True):
            snapshot = Jira(replay).snapshot(prepare_mapping(jira_fixture('mapping')), with_events=True)
            write_snapshot(snapshot, self.root / 'jira')
            mapping = self.root / 'mapping.json'
            mapping.write_bytes(canonical(jira_fixture('mapping')))
            live = audit.collect({'jira_mapping': str(mapping)}, transport=replay)
        saved = audit.collect({'jira_snapshot': str(self.root / 'jira')})
        self.assertEqual(saved.events, live.events)
        self.assertTrue(any(e['action'] == 'approve' for e in saved.events))
        self.assertGreater(len(live.raw), 1)

    def test_notion_snapshot_has_last_edit_only(self):
        reader = test_notion_reader.NotionReader()
        reader.setUp()
        self.addCleanup(reader.doCleanups)
        write_snapshot(reader.notion.snapshot(reader.mapping), self.root / 'notion')
        trail = audit.collect({'notion_snapshot': str(self.root / 'notion')})
        self.assertTrue(trail.events)
        self.assertEqual({e['action'] for e in trail.events}, {'modify'})

    def test_github_known_events_and_unknown_raw_event(self):
        payloads = json.loads((GH / 'responses.json').read_text())
        trail = audit.collect({'github_pr': 'example/controls#12'}, runner=github_runner(payloads))
        self.assertTrue({'approve', 'force_push', 'review_dismissed', 'base_change', 'merge'} <=
                        {e['action'] for e in trail.events})
        self.assertTrue(any(b'future_event' in raw for raw in trail.raw.values()))

    def assert_codes(self, trail, *expected, **options):
        codes = {row['code'] for row in audit.check(trail, **options)['findings']}
        self.assertFalse(set(expected) - codes, codes)
        return codes

    def test_git_changes_after_approval_rebind_completed_result_deletion_and_reason(self):
        trail = audit.collect(self.record_history())
        self.assert_codes(trail, 'RDS908', 'RDS909', 'RDS912', 'RDS913', 'RDS915', 'RDS917',
                          cr_pattern=r'\bCR-\d+\b')

    def test_git_declared_date_independence_and_role(self):
        options = self.record_history()
        path = self.root / 'records/SW-1.md'
        text = (EXAMPLE / 'records/sw/SW-1.md').read_text()
        path.write_text(text.replace('  by: carol', '  by: bob').replace('  on: 2026-10-19', '  on: 2026-10-01')
                        .replace('status: approved', 'status: obsolete'))
        self.git('add', 'records')
        self.git('commit', '-qm', 'Mark as obsolete', day=23)
        roles = self.root / 'roles.yml'
        roles.write_text('roles:\n  engineering: [carol]\n')
        options['roles'] = str(roles)
        self.assert_codes(audit.collect(options), 'RDS902', 'RDS907', 'RDS910', 'RDS914')

    def test_jira_approved_edit_and_approver_field(self):
        replay = Replay()
        for page in replay.data.values():
            value = page[1]
            for issue in value.get('issues', []) if isinstance(value, dict) else []:
                for name, users in issue['fields'].items():
                    if isinstance(users, list) and any(isinstance(user, dict) and 'accountId' in user for user in users):
                        issue['fields'][name] = [{'accountId': 'elsewhere-1'}]
        with patch.dict(os.environ, ENV, clear=True):
            snapshot = Jira(replay).snapshot(prepare_mapping(jira_fixture('mapping')), with_events=True)
        write_snapshot(snapshot, self.root / 'jira')
        self.assert_codes(audit.collect({'jira_snapshot': str(self.root / 'jira')}),
                          'RDS908', 'RDS911', 'RDS916', 'RDS929')

    def test_github_force_push_dismissal_base_and_sole_approver(self):
        payloads = json.loads((GH / 'responses.json').read_text())
        options = {'github_pr': 'example/controls#12'}
        self.assert_codes(audit.collect(options, runner=github_runner(payloads)), 'RDS922', 'RDS923', 'RDS924')
        payloads['issues/12/timeline'] = [x for x in payloads['issues/12/timeline'] if x['event'] != 'review_dismissed']
        payloads['pulls/12/reviews'][0]['state'] = 'APPROVED'
        payloads['pulls/12/commits'][0]['author']['login'] = 'leo'
        self.assert_codes(audit.collect(options, runner=github_runner(payloads)), 'RDS925')

    def test_jira_attribution_time_and_completeness(self):
        trail = audit.Trail()
        meta = trail.start('jira')
        meta['records'] = {'R-1': {}, 'R-2': {}}
        meta['content_fields'] = ['summary']
        meta['host_times'] = [{'host': '2026-01-03T08:30:00Z', 'local': '2026-01-03T08:00:00Z'}]
        trail.gap('jira', 'Changelog was partial.')
        for when, who, action, field, new in [
            ('2099-01-01T00:01:00+00:00', None, 'modify', 'summary', 'a'),
            ('2026-01-03T08:02:00+00:00', {'id': 'bot', 'type': 'app'}, 'modify', 'summary', 'b'),
            ('2026-01-03T08:03:00', None, 'transition', 'status', 'Outdated'),
            ('2026-01-03T08:04:00+00:00', 'leo', 'transition', 'status', 'Reopen'),
        ]:
            trail.events.append(audit.event('jira', 'R-1', when, who, action, field, new=new))
        self.assert_codes(trail, 'RDS900', 'RDS901', 'RDS903', 'RDS904', 'RDS905', 'RDS906',
                          'RDS918', 'RDS926', 'RDS927')

    def test_exception_checks_are_opt_in(self):
        trail = audit.Trail()
        trail.start('jira')['content_fields'] = ['summary']
        for minute, value in [(0, 'b'), (1, 'a'), (2, 'b')]:
            trail.events.append(audit.event('jira', 'R-1', f'2026-01-03T02:0{minute}:00Z', 'mira',
                                            'modify', 'summary', old='a' if value == 'b' else 'b', new=value))
        trail.events.append(audit.event('jira', 'R-1', '2026-01-03T02:03:00Z', 'leo', 'approve'))
        codes = self.assert_codes(trail)
        self.assertFalse({'RDS919', 'RDS920', 'RDS921'} & codes)
        self.assert_codes(trail, 'RDS919', 'RDS920', 'RDS921', checks='exceptions',
                          working_hours='07-19', tz='Etc/UTC')
        with self.assertRaisesRegex(ValueError, 'zone'):
            audit.check(trail, working_hours='07-19', tz='Invalid/Zone')

    def test_notion_every_requested_check_is_unassessable(self):
        trail = audit.Trail()
        trail.start('notion')
        report = audit.check(trail)
        self.assertEqual(len(report['checks']), len(report['findings']))
        self.assert_codes(trail, 'RDS928')

    def test_bundle_chain_first_broken_file_and_link(self):
        trail = audit.collect(self.record_history())
        original, later = self.root / 'original', self.root / 'later'
        digest = audit.capture(trail, original)
        self.assertEqual(audit.verify(original)['digest'], digest)
        audit.capture(trail, later, previous=original)
        self.assertEqual(audit.verify(later, chain=True)['chain'], 2)
        (original / 'events.jsonl').write_text('tampered\n')
        broken = audit.verify(original)
        self.assertEqual(broken['findings'][0]['record'], 'events.jsonl')
        self.assertIn('RDS930', {f['code'] for f in broken['findings']})
        self.assertIn('RDS931', {f['code'] for f in audit.verify(later, chain=True)['findings']})

    def test_bundle_metadata_without_a_previous_link_is_a_finding(self):
        bundle = self.root / 'bundle'
        audit.capture(audit.collect(self.record_history()), bundle)
        meta = json.loads((bundle / 'bundle.json').read_text())
        del meta['previous']
        data = canonical(meta) + b'\n'
        (bundle / 'bundle.json').write_bytes(data)
        manifest = bundle / audit.MANIFEST
        lines = [audit.sha(data).encode() + b'  bundle.json' if line.endswith(b'  bundle.json') else line
                 for line in manifest.read_bytes().splitlines()]
        manifest.write_bytes(b'\n'.join(lines) + b'\n')
        for chain in (False, True):
            with self.subTest(chain=chain):
                result = audit.verify(bundle, chain=chain)
                self.assertFalse(result['ok'])
                self.assertEqual([f['code'] for f in result['findings']], ['RDS930'])

    def test_approval_without_a_review_identity_does_not_stop_the_check(self):
        payloads = json.loads((GH / 'responses.json').read_text())
        trail = audit.collect({'github_pr': 'example/controls#12'}, runner=github_runner(payloads))
        approvals = [e for e in trail.events if e['action'] == 'approve']
        self.assertTrue(approvals)
        for e in approvals:
            e['host_id'] = None
        self.assertIn('findings', audit.check(trail))

    def test_csv_cells_cannot_start_a_formula(self):
        path = self.root / 'findings.csv'
        row = {field: '' for field in audit.CSV_FIELDS}
        row.update(code='RDS900', severity='review', actor='=cmd|x', detail=' =1+1', field='@sum', record='-1')
        audit.write_csv({'findings': [row]}, path)
        written = next(csv.DictReader(io.StringIO(path.read_text(encoding='utf-8'))))
        self.assertEqual((written['actor'], written['detail'], written['field'], written['record']),
                         ("'=cmd|x", "' =1+1", "'@sum", "'-1"))
        self.assertEqual(written['code'], 'RDS900')

    def test_against_live_detects_changed_values_deleted_events_and_unreachable_commits(self):
        opts = self.record_history()
        original_tip = self.git('rev-parse', 'HEAD')
        opts['github_pr'] = 'example/controls#12'
        payloads = json.loads((GH / 'responses.json').read_text())
        original = self.root / 'bundle'
        audit.capture(audit.collect(opts, runner=github_runner(payloads)), original)
        self.git('reset', '--hard', 'HEAD~1')
        payloads['issues/12/timeline'].pop(0)
        payloads['issues/12/timeline'][0]['current_ref'] = 'other-base'
        result = audit.verify(original, live=audit.collect(opts, runner=github_runner(payloads)))
        self.assertFalse(result['ok'])
        self.assertEqual({f['code'] for f in result['findings']}, {'RDS932', 'RDS933', 'RDS934'})
        self.assertTrue(any(original_tip in f['detail'] for f in result['findings']))
        partial = audit.verify(original, live=audit.Trail())
        self.assertEqual({f['code'] for f in partial['findings']}, {'RDS935'})

    def test_cli_against_live_without_sources_uses_captured_branch(self):
        opts = self.record_history()
        trail = audit.collect(opts)
        self.assertTrue(any(e['action'] == 'sign' and e['at'] is None
                            for e in trail.events if e['source'] == 'records'))
        bundle = self.root / 'bundle'
        audit.capture(trail, bundle)
        self.git('checkout', '-b', 'other', 'HEAD~1')
        result = subprocess.run([sys.executable, str(ROOT / 'tools/rds_audit.py'), 'verify', str(bundle),
                                 '--against-live'], capture_output=True, text=True, check=True)
        self.assertTrue(json.loads(result.stdout)['ok'])

    def test_review_events_checks_membership_shape_action_and_monotonic_time(self):
        first = audit.event('jira', 'R-1', '2026-01-03T08:03:00Z', 'mira', 'modify')
        second = audit.event('jira', 'R-1', '2026-01-03T08:02:00Z', 'mira', 'modify')
        result = audit.review_events([first, second, dict(first, record='R-2', action='invented'), {}], 'R-1')
        self.assertFalse(result['ok'])
        self.assertEqual({f['code'] for f in result['findings']}, {'RDS936', 'RDS937', 'RDS938', 'RDS905'})
        self.assertTrue(audit.review_events([second, first], 'R-1')['ok'])

    def test_review_record_keeps_disposition_and_reviewer_blank_and_refuses_overwrite(self):
        trail = audit.collect(self.record_history())
        bundle, note = self.root / 'bundle', self.root / 'review.md'
        digest = audit.capture(trail, bundle)
        audit.review_record(bundle, note)
        text = note.read_text()
        self.assertIn(digest, text)
        self.assertIn('RDS909', text)
        self.assertIn('Disposition: \n', text)
        self.assertIn('Rationale: \n', text)
        self.assertIn('Reviewer name: \n', text)
        with self.assertRaises(FileExistsError):
            audit.review_record(bundle, note)
        self.assertEqual(note.read_text(), text)

    def test_cli_writes_csv_and_checks_a_captured_bundle(self):
        bundle, csv_path = self.root / 'bundle', self.root / 'findings.csv'
        opts = self.record_history()
        audit.capture(audit.collect(opts), bundle)
        result = subprocess.run([sys.executable, str(ROOT / 'tools/rds_audit.py'), 'check', '--bundle', str(bundle),
                                 '--csv', str(csv_path), '--json'], capture_output=True, text=True, check=True)
        self.assertIn('limitations', json.loads(result.stdout))
        lines = csv_path.read_text().splitlines()
        self.assertEqual(lines[0], 'code,severity,source,record,at,actor,action,field,detail')
        self.assertTrue(any(line.startswith('RDS909,hold') for line in lines[1:]))
