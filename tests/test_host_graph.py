"""Snapshots written by the host readers load into the record graph."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))

LOAD_CODES = {'RDS500', 'RDS501', 'RDS502', 'RDS503', 'RDS504'}


class HostSnapshotsLoadIntoGraph(unittest.TestCase):
    def assert_loads(self, snapshot):
        import rds_graph
        from rds_hosts import write_snapshot
        with tempfile.TemporaryDirectory() as directory:
            write_snapshot(snapshot, directory)
            graph = rds_graph.load_snapshot(os.path.join(directory, 'snapshot.json'))
        reports = {profile: graph.report(profile) for profile in ('standalone', 'design-control')}
        for profile, report in reports.items():
            codes = {item['code'] for item in report['diagnostics']}
            self.assertFalse(codes & LOAD_CODES, (profile, codes))
            self.assertEqual(report['coverage_scope'], 'structural_only')
            self.assertEqual(report['complete'], snapshot['complete'])
        return reports

    def test_jira_snapshot_with_events(self):
        import test_jira_reader as jira_test
        from rds_jira import Jira, prepare_mapping
        with patch.dict(os.environ, jira_test.ENV, clear=True):
            snapshot = Jira(jira_test.Replay()).snapshot(prepare_mapping(jira_test.fixture('mapping')),
                                                         with_events=True)
        self.assertTrue(snapshot['events'])
        reports = self.assert_loads(snapshot)
        self.assertIsNotNone(reports['design-control']['coverage'])

    def test_jira_snapshot_with_edited_comment_and_app_actor(self):
        import test_jira_reader as jira_test
        from rds_jira import Jira, prepare_mapping
        with patch.dict(os.environ, jira_test.ENV, clear=True):
            snapshot = Jira(jira_test.Replay()).snapshot(prepare_mapping(jira_test.fixture('mapping')),
                                                         with_events=True)
        edited = dict(snapshot['events'][0], kind='comment_edit', field='comment')
        edited['actor'] = dict(edited['actor'], type='app')
        snapshot['events'].append(edited)
        self.assert_loads(snapshot)

    def test_jira_snapshot_with_edited_comment_and_unknown_editor(self):
        import test_jira_reader as jira_test
        from rds_jira import Jira, actor, prepare_mapping
        with patch.dict(os.environ, jira_test.ENV, clear=True):
            snapshot = Jira(jira_test.Replay()).snapshot(prepare_mapping(jira_test.fixture('mapping')),
                                                         with_events=True)
        # The reader's own representation of a comment edit with no updateAuthor.
        snapshot['events'].append(dict(snapshot['events'][0], kind='comment_edit', field='comment', actor=actor({})))
        self.assert_loads(snapshot)

    def test_notion_snapshot(self):
        import test_notion_reader as notion_test
        case = notion_test.NotionReader()
        case.setUp()
        try:
            snapshot = case.notion.snapshot(case.mapping)
        finally:
            case.doCleanups()
        self.assert_loads(snapshot)


if __name__ == '__main__':
    unittest.main()
