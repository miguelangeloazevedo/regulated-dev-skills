"""Synthetic data-source and page-property responses, with no network."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))


def fixture():
    return json.loads((ROOT / 'tests/fixtures/notion/responses.json').read_text())


class NotionReader(unittest.TestCase):
    def setUp(self):
        from rds_notion import Notion, prepare_mapping
        self.env = patch.dict(os.environ, {'RDS_NOTION_TOKEN': 'synthetic-private-value'}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.data = fixture()
        self.mapping = prepare_mapping(self.data['mapping'])
        self.calls = []
        self.notion = Notion(self.transport)

    def transport(self, method, url, headers, body):
        self.assertEqual(urlsplit(url).netloc, 'api.notion.com')
        self.assertEqual(headers['Notion-Version'], '2026-12-01')
        self.assertEqual(headers['Authorization'], 'Bearer synthetic-private-value')
        path = urlsplit(url).path
        if urlsplit(url).query:
            path += '?' + urlsplit(url).query
        self.calls.append((method, path, body))
        cursor = body.get('start_cursor') if body else None
        return 200, {}, self.data['responses'][method + ' ' + path + (':' + cursor if cursor else '')]

    def test_data_source_pagination_and_relation_ids(self):
        out = self.notion.snapshot(self.mapping)
        self.assertTrue(out['complete'], out['gaps'])
        records = {r['id']: r for r in out['records']}
        self.assertEqual(records['SW-1']['links']['derives_from'], ['UN-1'])
        self.assertEqual(records['SW-1']['title'], 'Display an alert')
        self.assertEqual(records['UN-1']['status'], 'approved')
        self.assertEqual(out['source']['approval_evidence_level'], 0)
        self.assertFalse(out['events'])
        self.assertNotIn('approval', records['UN-1'])
        self.assertTrue(any('start_cursor=opaque+%2F+relation' in path for _, path, _ in self.calls))

    def test_check_mapping_reads_schema_and_flags_missing_or_wrong_type(self):
        self.assertEqual(self.notion.check_mapping(self.mapping), [])
        schema = self.data['responses'][self.data['first_query'].replace('POST ', 'GET ').removesuffix('/query')]
        del schema['properties']['Name']
        schema['properties']['Status']['type'] = 'formula'
        gaps = self.notion.check_mapping(self.mapping)
        self.assertEqual([g['code'] for g in gaps], ['RDS711', 'RDS711'])

    def test_incomplete_request_status_survives_later_page(self):
        self.data['responses'][self.data['first_query']]['request_status'] = {'type': 'incomplete'}
        out = self.notion.snapshot(self.mapping)
        self.assertFalse(out['complete'])
        self.assertEqual(len(out['records']), 2)
        self.assertIn('RDS701', [g['code'] for g in out['gaps']])

    def test_database_multiple_data_sources_requires_explicit_id(self):
        response = self.data['responses'][self.data['database_request']]
        response['data_sources'].append({'id': '00000000-0000-0000-0000-000000000099'})
        out = self.notion.snapshot(self.mapping)
        self.assertFalse(out['complete'])
        self.assertTrue(any(g['code'] == 'RDS710' and 'data_source_id' in g['detail'] for g in out['gaps']))

    def test_missing_mapped_property_is_incomplete(self):
        del self.data['responses'][self.data['first_query']]['results'][0]['properties']['Name']
        out = self.notion.snapshot(self.mapping)
        self.assertFalse(out['complete'])
        self.assertIn('RDS707', [g['code'] for g in out['gaps']])

    def test_notional_identifier_is_not_parsed_from_url(self):
        from rds_hosts import HostError
        from rds_notion import prepare_mapping
        self.data['mapping']['record_types']['un']['data_source_id'] = 'https://example.invalid/database'
        with self.assertRaisesRegex(HostError, 'RDS702'):
            prepare_mapping(self.data['mapping'])

    def test_missing_token_names_only_variable(self):
        from rds_hosts import HostError
        from rds_notion import Notion
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(HostError, '^RDS709: RDS_NOTION_TOKEN$'):
                Notion(lambda *args: self.fail('unexpected request'))

    def test_comment_preview_and_explicit_write(self):
        from rds_hosts import HostError
        from rds_notion import add_comment
        target = self.data['comment_target']
        text = [{'type': 'text', 'text': {'content': 'Review needed'}}]
        preview = add_comment(target, text, self.transport)
        self.assertFalse(self.calls)
        with self.assertRaisesRegex(HostError, 'RDS708'):
            add_comment(target, text, self.transport, write=True)
        self.assertFalse(self.calls)
        result = add_comment(target, text, self.transport, write=True, fingerprint=preview['fingerprint'])
        self.assertTrue(result['written'])
        self.assertEqual(self.calls, [('POST', '/v1/comments', {'parent': {'page_id': target}, 'rich_text': text})])
