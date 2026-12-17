"""Exercise the recorded change-request check without live host reads."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import csv
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_jira_reader import ENV, Replay
from test_github_assurance import SHA
import validate


ROOT = Path(__file__).resolve().parents[1]
MAPPING = ROOT / 'tests/fixtures/jira/mapping.json'
EXAMPLE = ROOT / 'examples/infusion-rate-check/quality/records/sw/SW-1.md'
DAY = '2026-01-03'


class ChangeCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.quality = self.root / 'quality'
        self.records = self.quality / 'records'
        self.cr = self.records / 'cr/CR-1.md'
        self.cr.parent.mkdir(parents=True)
        self.target = self.records / 'sw/SW-1.md'
        self.target.parent.mkdir()
        self.target.write_text(EXAMPLE.read_text(encoding='utf-8'), encoding='utf-8')
        self.write_cr()

    def write_cr(self, status='approved', day='2026-01-02', scope='SW-1', approval=True):
        text = f'''---
id: CR-1
type: cr
title: Adjust the interval
status: {status}
authored_by: mira
affects: [{scope}]
'''
        if approval and status == 'approved':
            text += f'''approval:
  by: noor
  role: qa
  on: {day}
  revision: REVISION
'''
        text += '''---
## Change
Adjust the interval.
## Reason
Make the interval consistent.
## Impact
Recheck the interval.
'''
        self.cr.write_text(text.replace('REVISION', validate.revision_hash(text)), encoding='utf-8')

    def cli(self, *args, **kwargs):
        import rds_change
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = rds_change.main(['check-cr', *map(str, args), '--json'], cwd=self.root, **kwargs)
            except SystemExit as exc:
                code = exc.code
        return code, json.loads(out.getvalue()) if out.getvalue() else {}, err.getvalue()

    def git(self, *args):
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                   GIT_AUTHOR_DATE=DAY + 'T09:00:00+00:00', GIT_COMMITTER_DATE=DAY + 'T09:00:00+00:00')
        return subprocess.run(['git', '-c', 'user.name=Noor', '-c', 'user.email=noor@example.invalid',
                               '-c', 'commit.gpgsign=false', *args], cwd=self.root, env=env,
                              text=True, capture_output=True, check=True).stdout.strip()

    def range_with_change(self, *messages):
        self.git('init', '-q')
        self.git('add', str(self.cr), str(self.target))
        self.git('commit', '-qm', 'Baseline')
        self.target.write_text(self.target.read_text(encoding='utf-8') + '\nChanged.\n', encoding='utf-8')
        self.git('add', str(self.target))
        self.git('commit', '-q', *[arg for msg in messages for arg in ('-m', msg)])
        return 'HEAD~1..HEAD'

    def test_explicit_approved_cr_and_affects_schema(self):
        from rds_graph import load_records_dir
        graph = load_records_dir(self.quality)
        self.assertEqual(graph.records['CR-1']['links']['affects'], ['SW-1'])
        self.assertIn('affects', validate.schema_docs()['record.schema.json']['properties'])
        code, result, _ = self.cli('--records', self.quality, '--cr', 'CR-1')
        self.assertEqual(code, 0, result)
        self.assertEqual(result['crs']['CR-1']['affects'], ['SW-1'])
        self.assertIn('signatures', result['limitations'])

    def test_missing_and_non_cr_ids_hold(self):
        for rid in ('CR-2', 'SW-1'):
            with self.subTest(rid=rid):
                code, result, _ = self.cli('--records', self.quality, '--cr', rid)
                self.assertEqual(code, 1)
                self.assertEqual(result['findings'][0]['code'], 'RDS801')

    def test_draft_and_absent_approval_hold(self):
        for status in ('draft', 'approved'):
            with self.subTest(status=status):
                self.write_cr(status=status, approval=False)
                code, result, _ = self.cli('--records', self.quality, '--cr', 'CR-1')
                self.assertEqual(code, 1)
                self.assertIn('RDS802', [f['code'] for f in result['findings']])

    def test_stale_approval_holds(self):
        self.cr.write_text(self.cr.read_text(encoding='utf-8') + 'New impact.\n', encoding='utf-8')
        code, result, _ = self.cli('--records', self.quality, '--cr', 'CR-1')
        self.assertEqual(code, 1)
        self.assertEqual(result['findings'][0]['code'], 'RDS804')

    def test_roles_disallow_unlisted_approver_role(self):
        roles = self.quality / 'roles.yml'
        roles.write_text('roles:\n  qa: [noor]\n  engineering: [mira]\napprovers:\n  cr: [engineering]\n', encoding='utf-8')
        code, result, _ = self.cli('--records', self.quality, '--roles', roles, '--cr', 'CR-1')
        self.assertEqual(code, 1)
        self.assertIn('RDS808', [f['code'] for f in result['findings']])
        roles.write_text(roles.read_text(encoding='utf-8').replace('cr: [engineering]', 'cr: [qa]'), encoding='utf-8')
        self.assertEqual(self.cli('--records', self.quality, '--roles', roles, '--cr', 'CR-1')[0], 0)

    def test_commit_body_citation_covers_changed_record(self):
        interval = self.range_with_change('Adjust interval', 'Implements CR-1.')
        code, result, _ = self.cli('--records', self.quality, '--range', interval, '--require-scope')
        self.assertEqual(code, 0, result)
        self.assertEqual(result['changed_records'], ['SW-1'])

    def test_uncited_commit_holds(self):
        interval = self.range_with_change('Adjust interval')
        code, result, _ = self.cli('--records', self.quality, '--range', interval)
        self.assertEqual(code, 1)
        self.assertEqual(result['findings'][0]['code'], 'RDS800')
        self.assertEqual(result['findings'][0]['object'], self.git('rev-parse', 'HEAD'))

    def test_uncited_merge_requires_explicit_exception(self):
        self.range_with_change('Adjust interval CR-1')
        self.git('checkout', '-qb', 'side', 'HEAD~1')
        self.git('commit', '--allow-empty', '-qm', 'Side change CR-1')
        self.git('checkout', '-q', '-')
        self.git('merge', '--no-ff', '-qm', 'Join histories', 'side')
        args = ('--records', self.quality, '--range', 'HEAD~2..HEAD')
        self.assertEqual(self.cli(*args)[0], 1)
        self.assertEqual(self.cli(*args, '--allow-uncited-merges')[0], 0)

    def test_records_outside_scope_are_opt_in_and_exported(self):
        self.write_cr(scope='CR-1')
        interval = self.range_with_change('Adjust interval CR-1')
        args = ('--records', self.quality, '--range', interval)
        self.assertEqual(self.cli(*args)[0], 0)
        path = self.root / 'findings.csv'
        code, result, _ = self.cli(*args, '--require-scope', '--csv', path)
        self.assertEqual(code, 1)
        self.assertEqual(result['findings'][0]['code'], 'RDS807')
        with path.open(encoding='utf-8', newline='') as handle:
            self.assertEqual(list(csv.DictReader(handle)), result['findings'])

    def test_late_approval_warns_without_holding(self):
        self.write_cr(day='2026-01-04')
        interval = self.range_with_change('Adjust interval CR-1')
        code, result, _ = self.cli('--records', self.quality, '--range', interval)
        self.assertEqual(code, 0, result)
        warning = result['findings'][0]
        self.assertEqual((warning['code'], warning['severity']), ('RDS806', 'warning'))
        self.assertIn(self.git('rev-parse', 'HEAD'), warning['message'])

    def test_deleted_record_is_checked_for_scope(self):
        self.write_cr(scope='CR-1')
        self.range_with_change('Adjust interval CR-1')
        self.git('rm', str(self.target))
        self.git('commit', '-qm', 'Remove interval CR-1')
        code, result, _ = self.cli('--records', self.quality, '--range', 'HEAD~1..HEAD', '--require-scope')
        self.assertEqual(code, 1)
        self.assertIn('RDS807', [f['code'] for f in result['findings']])
        self.assertEqual(result['changed_records'], ['SW-1'])

    def jira_snapshot(self, replay):
        from rds_hosts import load_mapping
        from rds_jira import Jira, prepare_mapping
        with patch.dict(os.environ, ENV, clear=True):
            return Jira(replay).snapshot(prepare_mapping(load_mapping(MAPPING)))

    def snapshot_path(self, payload):
        from rds_hosts import write_snapshot
        directory = self.root / 'snapshot'
        write_snapshot(payload, directory)
        return directory / 'snapshot.json'

    def test_jira_snapshot_and_mapping_use_authorisation_and_scope(self):
        replay = Replay()
        snapshot = self.snapshot_path(self.jira_snapshot(replay))
        code, result, _ = self.cli('--snapshot', snapshot, '--cr', 'DC-100008')
        self.assertEqual(code, 0, result)
        self.assertEqual(result['require'], 'authorised')
        self.assertEqual(result['crs']['DC-100008']['affects'], ['DC-100003'])
        with patch.dict(os.environ, ENV, clear=True):
            code, result, _ = self.cli('--mapping', MAPPING, '--pr', 1, '--repo', 'owner/repo',
                                       runner=self.gh('DC-100008'), jira_transport=Replay())
        self.assertEqual(code, 0, result)
        self.assertEqual(result['crs']['DC-100008']['approval']['via'], 'jira_changelog')

    def test_authorisation_requires_proposal_history(self):
        replay = Replay()
        replay.data['POST changelog/bulkfetch'][1]['issueChangeLogs'][-1]['changeHistories'].pop()
        snapshot = self.snapshot_path(self.jira_snapshot(replay))
        args = ('--snapshot', snapshot, '--cr', 'DC-100008')
        code, result, _ = self.cli(*args)
        self.assertEqual(code, 1)
        self.assertEqual(result['findings'][0]['code'], 'RDS803')
        self.assertEqual(self.cli(*args, '--require', 'approved')[0], 0)

    def test_jira_content_changed_after_approval_holds(self):
        replay = Replay()
        histories = replay.data['POST changelog/bulkfetch'][1]['issueChangeLogs'][-1]['changeHistories']
        histories.append(dict(histories[-1], id='999', created='2026-02-01T10:00:00.000+0000',
                              items=[{'field': 'summary', 'fromString': 'Before', 'toString': 'After'}]))
        snapshot = self.snapshot_path(self.jira_snapshot(replay))
        code, result, _ = self.cli('--snapshot', snapshot, '--cr', 'DC-100008')
        self.assertEqual(code, 1)
        self.assertEqual(result['findings'][0]['code'], 'RDS805')

    def test_incomplete_snapshot_holds(self):
        replay = Replay()
        replay.data['POST search/jql:next / 2'] = [403, {}]
        snapshot = self.snapshot_path(self.jira_snapshot(replay))
        code, result, _ = self.cli('--snapshot', snapshot, '--cr', 'DC-100008')
        self.assertEqual(code, 1)
        self.assertEqual(result['findings'][0]['code'], 'RDS809')
        self.assertFalse(result['complete'])
        self.assertTrue(result['gaps'])

    def gh(self, reference):
        def runner(args, **kwargs):
            self.assertEqual(args, ['gh', 'pr', 'view', '1', '--repo', 'owner/repo',
                                    '--json', 'title,body,headRefName,commits'])
            pr = {'title': 'Adjust interval', 'body': '', 'headRefName': 'feature/' + reference,
                  'commits': [{'oid': SHA, 'messageHeadline': 'Adjust', 'messageBody': ''}]}
            return subprocess.CompletedProcess(args, 0, json.dumps(pr), '')
        return runner

    def test_pr_branch_citation_with_injected_command_runner(self):
        code, result, _ = self.cli('--records', self.quality, '--pr', 1, '--repo', 'owner/repo',
                                   '--cr-pattern', r'CR-[0-9]+', runner=self.gh('CR-1'))
        self.assertEqual(code, 0, result)
        self.assertIn('CR-1', result['crs'])

    def test_pr_merge_exception_needs_recorded_parents(self):
        def runner(args, **kwargs):
            if args[:3] == ['gh', 'pr', 'view']:
                value = {'title': 'Adjust interval', 'body': '', 'headRefName': 'feature', 'commits': [
                    {'oid': SHA, 'messageHeadline': 'Adjust CR-1', 'messageBody': ''},
                    {'oid': 'b' * 40, 'messageHeadline': 'Join histories', 'messageBody': ''},
                ]}
            else:
                self.assertEqual(args, ['gh', 'api', '--method', 'GET', 'repos/owner/repo/commits/' + 'b' * 40])
                value = {'sha': 'b' * 40, 'parents': [{'sha': SHA}, {'sha': 'c' * 40}]}
            return subprocess.CompletedProcess(args, 0, json.dumps(value), '')

        args = ('--records', self.quality, '--pr', 1, '--repo', 'owner/repo')
        code, result, _ = self.cli(*args, runner=runner)
        self.assertEqual(code, 1)
        self.assertEqual(result['findings'][0]['code'], 'RDS800')
        self.assertEqual(self.cli(*args, '--allow-uncited-merges', runner=runner)[0], 0)

    def test_pr_commit_view_does_not_pass_on_a_full_unverified_page(self):
        def runner(args, **kwargs):
            value = {'title': 'Adjust CR-1', 'body': '', 'headRefName': 'feature', 'commits': [
                {'oid': f'{index:040x}', 'messageHeadline': 'Adjust', 'messageBody': ''} for index in range(100)
            ]}
            return subprocess.CompletedProcess(args, 0, json.dumps(value), '')

        code, result, _ = self.cli('--records', self.quality, '--pr', 1, '--repo', 'owner/repo', runner=runner)
        self.assertEqual(code, 1)
        self.assertFalse(result['complete'])
        self.assertEqual(result['findings'][0]['code'], 'RDS809')

    def test_invalid_input_is_usage_error_without_running_commands(self):
        def forbidden(*args, **kwargs):
            self.fail('Invalid input must not run a command')
        args = ('--records', self.quality)
        for change in (('--range', 'HEAD...HEAD'), ('--pr', 1, '--repo', '--bad'),
                       ('--cr', 'CR-1', '--cr-pattern', '['), ('--cr', 'CR-1', '--require-scope')):
            with self.subTest(change=change):
                code, _, _ = self.cli(*args, *change, runner=forbidden)
                self.assertEqual(code, 2)


if __name__ == '__main__':
    unittest.main()
