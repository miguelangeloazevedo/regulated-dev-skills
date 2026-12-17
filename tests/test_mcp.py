"""Exercise the MCP boundary through the public SDK, without live hosts."""
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

if sys.version_info < (3, 10):
    raise unittest.SkipTest('MCP tests need Python 3.10 or later')
if importlib.util.find_spec('mcp') is None:
    raise unittest.SkipTest('MCP tests need the official mcp SDK')

from mcp import Client
from mcp.client.stdio import StdioServerParameters
from mcp.types import ListRootsResult, Root
from test_audit import GH, github_runner
from test_host_operations import PAGE, Replay as HostReplay, fixture as host_fixture
from test_jira_reader import ENV, Replay as JiraReplay, fixture as jira_fixture
import test_notion_reader

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / 'mcp-server' / 'server.py'
EXAMPLE = ROOT / 'examples' / 'infusion-rate-check' / 'quality'


def load_server():
    spec = importlib.util.spec_from_file_location('rds_mcp_server', ENTRY)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class MCPTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        space = tempfile.TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.space = Path(space.name).resolve()
        self.module = load_server()

    async def call(self, client, name, **args):
        result = await client.call_tool(name, json.loads(json.dumps(args, default=str)))
        self.assertFalse(result.is_error, result.content)
        return result.structured_content

    async def refusal(self, client, name, code, **args):
        result = await client.call_tool(name, json.loads(json.dumps(args, default=str)))
        self.assertTrue(result.is_error, result)
        self.assertIn(code, str(result.content))
        return str(result.content)

    async def test_stdio(self):
        records = self.space / 'quality'
        shutil.copytree(EXAMPLE, records)
        launch = StdioServerParameters(command=sys.executable, args=[str(ENTRY), '--root', str(self.space)])
        async with Client(launch) as client:
            self.assertIn('validate_records', {tool.name for tool in (await client.list_tools()).tools})
            value = await self.call(client, 'validate_records', records=records)
            self.assertIn('coverage', value)

    async def test_roots_and_diagnostics(self):
        scoped = self.space / 'scoped'
        scoped.mkdir()
        outside = self.space / 'outside.md'
        outside.write_text('fixture', encoding='utf-8')
        link = scoped / 'link.md'
        link.symlink_to(outside)
        inside = scoped / 'inside.md'
        inside.write_text('fixture', encoding='utf-8')

        async def list_roots(context):
            return ListRootsResult(roots=[Root(uri=scoped.as_uri())])

        server = self.module.build_server([self.space])
        async with Client(server, list_roots_callback=list_roots) as client:
            await self.call(client, 'record_hash', path=inside)
            for path in (outside, link, scoped / '..' / outside.name, EXAMPLE):
                await self.refusal(client, 'record_hash', 'RDS960', path=path)
            await self.refusal(client, 'record_hash', 'RDS961', path=scoped / 'missing')
            await self.refusal(client, 'validate_records', 'RDS960', records=scoped)
            await self.refusal(client, 'impact_write', 'RDS960', target=f'file:{self.space}', changed=['SW-1'])

    async def test_no_root_widening_or_empty_fallback(self):
        root = self.space / 'approved'
        root.mkdir()
        allowed = root / 'allowed.md'
        denied = self.space / 'denied.md'
        for path in (allowed, denied):
            path.write_text('fixture', encoding='utf-8')
        roots = [Root(uri=self.space.as_uri())]

        async def list_roots(context):
            return ListRootsResult(roots=roots)

        async with Client(self.module.build_server([root]), list_roots_callback=list_roots) as client:
            await self.call(client, 'record_hash', path=allowed)
            await self.refusal(client, 'record_hash', 'RDS960', path=denied)
            roots.clear()
            await self.refusal(client, 'record_hash', 'RDS960', path=allowed)

    async def test_catalogue(self):
        async with Client(self.module.build_server([ROOT])) as client:
            tools = {item.name: item for item in (await client.list_tools()).tools}
            names = '''validate_repo validate_records record_hash trace_report scan_test_code check_change_request
                impact_analyse audit_check audit_verify review_event_sequence check_document_register assurance_validate
                jira_discover jira_check_mapping jira_snapshot notion_check_mapping notion_snapshot notion_page_activity
                notion_page_fingerprint jira_check_register notion_check_register github_materialise github_issue_snapshot
                github_pr_history audit_capture impact_write notion_baseline audit_review_record'''.split()
            self.assertEqual(set(names), set(tools))
            for name, tool in tools.items():
                with self.subTest(tool=name):
                    self.assertTrue(tool.description)
                    schema = tool.input_schema
                    self.assertEqual(schema['type'], 'object')
                    self.assertTrue(schema['properties'])
                    self.assertTrue(all('type' in value or 'anyOf' in value
                                        for value in schema['properties'].values()))
                    self.assertFalse({'ctx', 'argv', 'token', 'secret', 'password'} & schema['properties'].keys())
                    annotations = tool.annotations
                    self.assertIsNotNone(annotations)
                    for hint in ('read_only_hint', 'destructive_hint', 'idempotent_hint', 'open_world_hint'):
                        self.assertIsInstance(getattr(annotations, hint), bool)
            self.assertTrue(tools['validate_repo'].annotations.read_only_hint)
            self.assertTrue(tools['jira_check_mapping'].annotations.open_world_hint)
            self.assertFalse(tools['jira_snapshot'].annotations.read_only_hint)
            self.assertTrue(tools['impact_write'].annotations.destructive_hint)
            prompts = {item.name: item for item in (await client.list_prompts()).prompts}
            expected = {}
            for path in ROOT.glob('skills/*/*/SKILL.md'):
                header, body, _ = self.module.split_frontmatter(path.read_text(encoding='utf-8'))
                meta = self.module.parse(header)
                expected[meta['name']] = meta, body
            self.assertEqual(set(prompts), set(expected))
            for name, prompt in prompts.items():
                meta, _ = expected[name]
                self.assertEqual(prompt.description, meta['description'])
                if 'argument-hint' in meta:
                    self.assertEqual(prompt.arguments[0].description, meta['argument-hint'])
                else:
                    self.assertFalse(prompt.arguments)
            prompt = await client.get_prompt('impact', arguments={'arguments': 'SW-1'})
            self.assertEqual(prompt.messages[0].content.text, expected['impact'][1] + '\n\nArguments: SW-1')
            resources = {str(item.uri) for item in (await client.list_resources()).resources}
            resource_paths = {f'rds://spec/{p.name}': p for p in (ROOT / 'spec').glob('*.md')}
            resource_paths.update({f'rds://presets/{p.parent.name}/{p.name}': p
                                   for p in ROOT.glob('presets/*/*.json')})
            self.assertEqual(resources, set(resource_paths))
            for uri in ('rds://spec/mcp.md', 'rds://presets/jira/generic.json'):
                resource = await client.read_resource(uri)
                self.assertEqual(resource.contents[0].text, resource_paths[uri].read_text(encoding='utf-8'))

    async def test_local_examples_and_bundle(self):
        async with Client(self.module.build_server([ROOT, self.space])) as client:
            self.assertTrue((await self.call(client, 'validate_repo', root=ROOT))['ok'])
            inputs = dict(records=EXAMPLE, roles=EXAMPLE / 'roles.yml', project=EXAMPLE.parent / 'AGENTS.md')
            self.assertTrue((await self.call(client, 'validate_records', **inputs))['ok'])
            release = await self.call(client, 'validate_records', mode='release', **inputs)
            self.assertFalse(release['ok'])
            path = EXAMPLE / 'records/sw/SW-1.md'
            self.assertEqual((await self.call(client, 'record_hash', path=path))['hash'],
                             self.module.validate.revision_hash(path.read_text(encoding='utf-8')))
            csv = self.space / 'trace.csv'
            code = ROOT / 'tests/fixtures/testscan'
            trace = await self.call(client, 'trace_report', **inputs, scan_tests=code, csv=csv)
            self.assertIn('test_code', trace)
            self.assertTrue(csv.is_file())
            await self.refusal(client, 'trace_report', 'RDS962', **inputs, csv=csv)
            scan = await self.call(client, 'scan_test_code', root=code, **inputs)
            self.assertEqual(scan, trace['test_code'])
            change = await self.call(client, 'check_change_request', **inputs, cr=['CR-1'])
            self.assertNotEqual(change['status'], 'pass')
            impact = await self.call(client, 'impact_analyse', **inputs, changed=['SW-1'])
            self.assertEqual(impact['report']['fingerprint'], impact['fingerprint'])
            self.assertIn('SW-1', impact['markdown'])
            audit_inputs = dict(records=EXAMPLE / 'records', roles=EXAMPLE / 'roles.yml')
            self.assertTrue((await self.call(client, 'audit_check', **audit_inputs))['complete'])
            bundle = self.space / 'bundle'
            captured = await self.call(client, 'audit_capture', out=bundle, **audit_inputs)
            self.assertTrue(captured['complete'])
            self.assertTrue((await self.call(client, 'audit_verify', directory=bundle))['ok'])
            source = bundle / 'events.jsonl'
            first = json.loads(source.read_text(encoding='utf-8').splitlines()[0])
            events = self.space / 'events.json'
            events.write_text(json.dumps(first), encoding='utf-8')
            sequence = await self.call(client, 'review_event_sequence', path=events, object_id=first['record'])
            self.assertFalse(any(f['code'] in ('RDS936', 'RDS937') for f in sequence['findings']))
            out = self.space / 'review.md'
            await self.call(client, 'audit_review_record', bundle=bundle, out=out)
            self.assertIn(captured['digest'], out.read_text(encoding='utf-8'))
            await self.refusal(client, 'audit_review_record', 'RDS962', bundle=bundle, out=out)
            self.assertEqual((await self.call(client, 'assurance_validate', root=ROOT))['status'], 'structural_only')

    async def test_impact_file_confirmation_and_retry(self):
        request = dict(target=f'file:{self.space}', records=EXAMPLE, changed=['SW-1'])
        async with Client(self.module.build_server([ROOT, self.space])) as client:
            preview = await self.call(client, 'impact_write', **request)
            self.assertFalse(preview['written'])
            self.assertFalse(list(self.space.iterdir()))
            for candidate in ({}, {'fingerprint': '0' * 64}):
                await self.refusal(client, 'impact_write', 'RDS824', write=True, **request, **candidate)
                self.assertFalse(list(self.space.iterdir()))
            applied = await self.call(client, 'impact_write', write=True, fingerprint=preview['fingerprint'], **request)
            self.assertTrue(applied['written'])
            note, data = map(Path, applied['files'])
            self.assertEqual(note.read_text(encoding='utf-8'), preview['body']['markdown'])
            self.assertEqual(json.loads(data.read_bytes()), preview['body']['report'])
            before = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.space.iterdir()}
            again = await self.call(client, 'impact_write', write=True, fingerprint=preview['fingerprint'], **request)
            self.assertFalse(again['written'])
            self.assertTrue(again['deduplicated'])
            self.assertEqual(before, {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.space.iterdir()})

    def mapping(self, name, value):
        path = self.space / name
        path.write_text(json.dumps(value), encoding='utf-8')
        return path

    async def test_jira_fixture_snapshot_feeds_trace_and_audit(self):
        replay = JiraReplay()
        mapping = self.mapping('jira.json', jira_fixture('mapping'))
        out = self.space / 'jira'
        with patch.dict('os.environ', ENV, clear=True):
            async with Client(self.module.build_server([self.space], jira_transport=replay)) as client:
                self.assertTrue((await self.call(client, 'jira_discover', mapping=mapping))['complete'])
                self.assertTrue((await self.call(client, 'jira_check_mapping', mapping=mapping))['complete'])
                result = await self.call(client, 'jira_snapshot', mapping=mapping, out=out, with_events=True)
                self.assertTrue(result['complete'])
                self.assertTrue(result['events'])
                snapshot = out / 'snapshot.json'
                report = await self.call(client, 'trace_report', snapshot=snapshot, profile='design-control')
                self.assertTrue(report['complete'])
                audit = await self.call(client, 'audit_capture', jira_snapshot=out, out=self.space / 'audit')
                self.assertTrue(audit['complete'])
                await self.refusal(client, 'jira_snapshot', 'RDS962', mapping=mapping, out=out)

    async def test_notion_fixture_and_baseline(self):
        reader_data = test_notion_reader.fixture()
        mapping = self.mapping('notion.json', reader_data['mapping'])
        page_path = '/v1/pages/' + PAGE
        blocks_path = '/v1/blocks/' + PAGE + '/children'
        data = host_fixture('notion')
        chain = [('GET', page_path, data['page']), ('GET', blocks_path, dict(data['second'], results=[])),
                 ('GET', page_path, data['page'])]
        replay = HostReplay(('GET', page_path, data['page']), *chain, *chain)
        reader = test_notion_reader.NotionReader()
        reader.data, reader.calls = reader_data, []

        def transport(method, url, headers, body):
            if replay.steps and urlsplit(url).path == replay.steps[0][1]:
                return replay(method, url, headers, body)
            return reader.transport(method, url, headers, body)

        with patch.dict('os.environ', {'RDS_NOTION_TOKEN': 'synthetic-private-value'}, clear=True):
            async with Client(self.module.build_server([self.space], notion_transport=transport)) as client:
                self.assertTrue((await self.call(client, 'notion_check_mapping', mapping=mapping))['complete'])
                out = self.space / 'notion'
                result = await self.call(client, 'notion_snapshot', mapping=mapping, out=out)
                self.assertEqual({row['id'] for row in result['records']}, {'SW-1', 'UN-1'})
                await self.call(client, 'notion_page_activity', page_id=PAGE)
                fingerprint = await self.call(client, 'notion_page_fingerprint', page_id=PAGE)
                args = dict(page_id=PAGE, document='SPEC-1', revision='1', out=self.space)
                baseline = await self.call(client, 'notion_baseline', **args)
                self.assertEqual(baseline['fingerprint'], fingerprint['fingerprint'])
                self.assertTrue((self.space / 'SPEC-1--1.page-baseline.json').is_file())
                await self.refusal(client, 'notion_baseline', 'RDS962', **args)
                self.assertFalse(replay.steps)

    async def test_document_register_fixtures(self):
        keys = ('document_id', 'title', 'revision', 'status', 'owner', 'approved_by', 'approved_at',
                'effective_date', 'approved_fingerprint')
        statuses = dict(approved_statuses=['Approved'], effective_statuses=['In effect'])
        jira = self.mapping('jira.json', {'document_register': dict(statuses, jql='project = DOC',
            content_fields=['description'], fields=dict(zip(keys, ('customfield_10100', 'summary',
                'customfield_10101', 'status', 'customfield_10102', 'customfield_10103', 'customfield_10104',
                'customfield_10105', 'customfield_10106'))))})
        notion = self.mapping('notion.json', {'document_register': dict(statuses, data_source_id=PAGE,
            fields=dict(zip(keys, ('Document', 'Name', 'Revision', 'State', 'Owner', 'Reviewer', 'Approved',
                                   'Effective', 'Hash'))))})
        search = ('POST', '/rest/api/3/search/jql', host_fixture('jira')['search'])
        values = host_fixture('notion')
        page = ('GET', '/v1/pages/' + PAGE, values['page'])
        blocks = ('GET', '/v1/blocks/' + PAGE + '/children', dict(values['second'], results=[]))
        query = ('POST', '/v1/data_sources/' + PAGE + '/query', values['query'])
        with patch.dict('os.environ', dict(ENV, RDS_NOTION_TOKEN='synthetic-private-value'), clear=True):
            server = self.module.build_server([self.space], jira_transport=HostReplay(search, search),
                                              notion_transport=HostReplay(query, page, blocks, page))
            async with Client(server) as client:
                report = await self.call(client, 'jira_check_register', mapping=jira)
                self.assertEqual(report['rows'][0]['document_id'], 'SPEC-1')
                report = await self.call(client, 'notion_check_register', mapping=notion)
                self.assertEqual(report['rows'][0]['document_id'], 'SPEC-1')
                report = await self.call(client, 'check_document_register', host='jira', mapping=jira,
                                         baselines=self.space)
                self.assertEqual(report['rows'][0]['document_id'], 'SPEC-1')

    async def test_github_fixtures(self):
        data = host_fixture('github')
        responses = iter(data[key] for key in ('repo', 'tree', 'blob', 'issues'))
        history = github_runner(json.loads((GH / 'responses.json').read_bytes()))

        def run(args):
            if any('repos/example/controls/' in arg for arg in args):
                return history(args)
            return json.dumps(next(responses)).encode()

        async with Client(self.module.build_server([self.space], gh_runner=run)) as client:
            repo = 'fictional/instruments'
            tree = self.space / 'tree'
            result = await self.call(client, 'github_materialise', repository=repo, out=tree, include=['src/*.txt'])
            self.assertTrue(result['complete'])
            self.assertEqual((tree / 'src/check.txt').read_bytes(), b'check\n')
            result = await self.call(client, 'github_issue_snapshot', repository=repo, label='needs review',
                                     out=self.space / 'issues.json')
            self.assertTrue(result['complete'])
            trail = await self.call(client, 'github_pr_history', pull_request='example/controls#12')
            self.assertIn('force_push', {event['action'] for event in trail['events']})

    async def test_audit_check_jira_snapshot(self):
        replay = JiraReplay()
        mapping = self.mapping('jira.json', jira_fixture('mapping'))
        server = self.module.build_server([self.space], jira_transport=replay)
        async with Client(server) as client:
            with patch.dict('os.environ', ENV, clear=True):
                out = self.space / 'jira'
                await self.call(client, 'jira_snapshot', mapping=mapping, out=out, with_events=True)
                live = await self.call(client, 'audit_check', jira_mapping=mapping)
            saved = await self.call(client, 'audit_check', jira_snapshot=out)
            self.assertTrue(saved['complete'], saved)
            self.assertTrue(any(f['source'] == 'jira' for f in saved['findings']))
            self.assertTrue(live['complete'], live)

    async def test_audit_check_github_pull_request(self):
        run = github_runner(json.loads((GH / 'responses.json').read_bytes()))
        async with Client(self.module.build_server([self.space], gh_runner=run)) as client:
            value = await self.call(client, 'audit_check', github_pr='example/controls#12')
            self.assertTrue(any(f['source'] == 'github' and f['action'] == 'force_push'
                                for f in value['findings']), value)

    async def test_audit_check_rejects_conflicting_sources(self):
        fixture = self.space / 'unused'
        run = github_runner(json.loads((GH / 'responses.json').read_bytes()))
        async with Client(self.module.build_server([self.space], gh_runner=run)) as client:
            await self.call(client, 'audit_check', github_pr='example/controls#12')
            for args in ({'jira_snapshot': fixture, 'jira_mapping': fixture},
                         {'bundle': fixture, 'github_pr': 'example/controls#12'},
                         {'notion_snapshot': fixture, 'branch': 'main'},
                         {'jira_snapshot': fixture, 'roles': fixture}):
                with self.subTest(args=args):
                    await self.refusal(client, 'audit_check', 'RDS961', **args)

    async def test_audit_verify_compares_captured_and_explicit_sources(self):
        run = github_runner(json.loads((GH / 'responses.json').read_bytes()))
        source = dict(github_pr='example/controls#12')
        bundle = self.space / 'bundle'
        async with Client(self.module.build_server([self.space], gh_runner=run)) as client:
            await self.call(client, 'audit_capture', out=bundle, **source)
            for selectors in ({}, source):
                value = await self.call(client, 'audit_verify', directory=bundle, against_live=True, **selectors)
                self.assertFalse(any(f['code'] in ('RDS932', 'RDS933') for f in value['findings']), value)
            await self.refusal(client, 'audit_verify', 'RDS961', directory=bundle, **source)
            await self.refusal(client, 'audit_verify', 'RDS961', directory=bundle, against_live=True, chain=True)

    async def test_audit_verify_confines_captured_selectors(self):
        bundle = self.space / 'bundle'
        async with Client(self.module.build_server([ROOT, self.space])) as client:
            await self.call(client, 'audit_capture', out=bundle, records=EXAMPLE / 'records')
        async with Client(self.module.build_server([self.space])) as client:
            await self.refusal(client, 'audit_verify', 'RDS960', directory=bundle, against_live=True)

    async def test_change_request_github_pull_request(self):
        calls = []

        def run(args):
            calls.append(args)
            return json.dumps({'title': 'Adjust interval', 'body': '', 'headRefName': 'feature/CR-1',
                               'commits': [{'oid': 'a' * 40, 'messageHeadline': 'Adjust',
                                            'messageBody': ''}]}).encode()

        async with Client(self.module.build_server([ROOT], gh_runner=run)) as client:
            value = await self.call(client, 'check_change_request', records=EXAMPLE, pull_request=12,
                                    github_repository='example/controls')
            self.assertTrue(any(f['code'] == 'RDS801' and f['object'] == 'CR-1' for f in value['findings']), value)
            self.assertEqual(calls, [['gh', 'pr', 'view', '12', '--repo', 'example/controls',
                                      '--json', 'title,body,headRefName,commits']])

    async def test_change_request_jira_mapping(self):
        mapping = self.mapping('jira.json', jira_fixture('mapping'))
        replay = JiraReplay()
        with patch.dict('os.environ', ENV, clear=True):
            async with Client(self.module.build_server([self.space], jira_transport=replay)) as client:
                value = await self.call(client, 'check_change_request', mapping=mapping, cr=['DC-100008'])
                self.assertEqual(value['status'], 'pass', value)
                self.assertEqual(value['crs']['DC-100008']['approval']['via'], 'jira_changelog')
                self.assertTrue(replay.calls)

    async def test_change_request_refuses_invalid_source_and_change_set_combinations(self):
        async with Client(self.module.build_server([ROOT])) as client:
            for args in ({'pull_request': 0, 'github_repository': 'example/controls'},
                         {'pull_request': 12}, {'github_repository': 'example/controls', 'cr': ['CR-1']},
                         {'pull_request': 12, 'github_repository': 'https://example.invalid/repo'},
                         {'pull_request': 12, 'github_repository': 'example/controls', 'cr': ['CR-1']},
                         {'pull_request': 12, 'github_repository': 'example/controls', 'require_scope': True},
                         {'mapping': EXAMPLE / 'roles.yml', 'cr': ['CR-1']}):
                with self.subTest(args=args):
                    await self.refusal(client, 'check_change_request', 'RDS961', records=EXAMPLE, **args)

    async def check_csv(self, tool, option, expected, *, excel=False, **args):
        scoped = self.space / 'scoped'
        scoped.mkdir()
        outside = self.space / 'outside.csv'
        inside = scoped / 'report.csv'
        async with Client(self.module.build_server([ROOT, scoped])) as client:
            metadata = {item.name: item.annotations for item in (await client.list_tools()).tools}
            await self.refusal(client, tool, 'RDS960', **args, **{option: outside})
            self.assertFalse(outside.exists())
            await self.call(client, tool, **args, **{option: inside})
            contents = inside.read_bytes()
            self.assertIn(expected, contents)
            if excel:
                self.assertTrue(contents.startswith(b'\xef\xbb\xbf'))
                self.assertIn(b'\r\n', contents)
            await self.refusal(client, tool, 'RDS962', **args, **{option: inside})
            self.assertEqual(inside.read_bytes(), contents)
            annotations = metadata[tool]
            assert annotations is not None
            self.assertFalse(annotations.read_only_hint)
            self.assertEqual(annotations.open_world_hint, tool in {'audit_check', 'check_change_request'})

    async def test_validate_records_csv(self):
        await self.check_csv('validate_records', 'csv', b'SW-1,', records=EXAMPLE, csv_excel=True, excel=True)

    async def test_validate_records_csv_links(self):
        await self.check_csv('validate_records', 'csv_links', b',derives_from,', records=EXAMPLE)

    async def test_validate_records_refuses_one_destination_for_both_csv_outputs(self):
        out = self.space / 'report.csv'
        async with Client(self.module.build_server([ROOT, self.space])) as client:
            await self.refusal(client, 'validate_records', 'RDS961', records=EXAMPLE, csv=out, csv_links=out)
            self.assertFalse(out.exists())

    async def test_change_request_csv(self):
        await self.check_csv('check_change_request', 'csv', b'RDS801', records=EXAMPLE, cr=['CR-999'])

    async def test_audit_check_csv(self):
        await self.check_csv('audit_check', 'csv', b'code,severity,source,record', records=EXAMPLE / 'records')

    async def test_impact_analyse_csv(self):
        await self.check_csv('impact_analyse', 'csv', b'SW-1,', records=EXAMPLE, changed=['SW-1'],
                             csv_excel=True, excel=True)

    async def test_impact_analyse_excel_requires_csv(self):
        async with Client(self.module.build_server([ROOT])) as client:
            await self.refusal(client, 'impact_analyse', 'RDS820', records=EXAMPLE, changed=['SW-1'], csv_excel=True)

    async def test_document_register_csv(self):
        keys = ('document_id', 'title', 'revision', 'status', 'owner', 'approved_by', 'approved_at',
                'effective_date', 'approved_fingerprint')
        statuses = dict(approved_statuses=['Approved'], effective_statuses=['In effect'])
        jira = self.mapping('jira.json', {'document_register': dict(statuses, jql='project = DOC',
            content_fields=['description'], fields=dict(zip(keys, ('customfield_10100', 'summary',
                'customfield_10101', 'status', 'customfield_10102', 'customfield_10103', 'customfield_10104',
                'customfield_10105', 'customfield_10106'))))})
        notion = self.mapping('notion.json', {'document_register': dict(statuses, data_source_id=PAGE,
            fields=dict(zip(keys, ('Document', 'Name', 'Revision', 'State', 'Owner', 'Reviewer', 'Approved',
                                   'Effective', 'Hash'))))})
        data = host_fixture('notion')
        search = ('POST', '/rest/api/3/search/jql', host_fixture('jira')['search'])
        query = ('POST', '/v1/data_sources/' + PAGE + '/query', data['query'])
        page = ('GET', '/v1/pages/' + PAGE, data['page'])
        blocks = ('GET', '/v1/blocks/' + PAGE + '/children', dict(data['second'], results=[]))
        scoped = self.space / 'scoped'
        scoped.mkdir()
        server = self.module.build_server([self.space],
                                          jira_transport=HostReplay(search, search),
                                          notion_transport=HostReplay(query, page, blocks, page))
        with patch.dict('os.environ', dict(ENV, RDS_NOTION_TOKEN='synthetic-private-value'), clear=True):
            async with Client(server) as client:
                for name, args in [('jira_check_register', dict(mapping=jira)),
                                   ('notion_check_register', dict(mapping=notion)),
                                   ('check_document_register', dict(host='jira', mapping=jira, baselines=scoped))]:
                    with self.subTest(tool=name):
                        out = scoped / (name + '.csv')
                        await self.call(client, name, csv=out, **args)
                        self.assertIn(b'SPEC-1', out.read_bytes())
                        await self.refusal(client, name, 'RDS962', csv=out, **args)

    async def test_errors_do_not_echo_environment_values(self):
        sentinel = 'synthetic-private-value'

        def failing_transport(*args):
            raise ValueError(sentinel)

        with patch.dict('os.environ', {'RDS_NOTION_TOKEN': sentinel}, clear=True):
            server = self.module.build_server([self.space], notion_transport=failing_transport)
            async with Client(server) as client:
                result = await self.refusal(client, 'notion_page_activity', 'RDS700', page_id=PAGE)
                self.assertNotIn(sentinel, result)
