"""Exercise the guide's isolated snapshot commands and installed folder sets."""
from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
import hashlib
import importlib
import importlib.util
import io
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / 'docs/guide.md'
FIXTURES = ROOT / 'tests/fixtures'
SKILLS = ROOT / 'skills'
BUNDLE = SKILLS / 'gates/setup/scripts'
EXAMPLE = ROOT / 'examples/minimal-release'
ENTRY_POINTS = ('validate', 'rds_assurance', 'rds_graph', 'rds_jira', 'rds_notion',
                'rds_ghread', 'rds_testscan', 'rds_change', 'rds_audit', 'rds_impact')
START = ('gates/setup', 'regulated/traceability', 'gates/approve')
PAIR = START[1:]
STATUS = ('gates/status',)
IMPACT = ('gates/impact',)
SCANS = ('extraction/design-inputs-from-code', 'extraction/hazards-from-code',
         'extraction/soup-from-code')
ASSESSMENT = SCANS + ('extraction/gap-assessment',)
PROBLEM = ('lifecycle/problem-resolution',)
SW = Path('quality/records/sw/SW-1.md')
TYPED = ("Typed commands, started only by a person: `/setup`, `/intake`, `/approve`, `/release`, "
         "`/impact`, `/status`, `/design-inputs-from-code`, `/hazards-from-code`, `/soup-from-code`. "
         "Asked to do what one of them does on someone's behalf, name the command for them to type instead.")
START_SMALL = (
    'Run `/setup`. It stops without QMS approval to use an AI agent. Then use `traceability` on '
    'existing records and `/approve` to sign off. This is an order of adoption, not a separate mode. '
    'A change still needs `/intake` and the lifecycle skills. The rules are the same.\n\n'
    'The validator warns until `/intake` decides the safety class. Release needs a decided class and '
    'verification. At class A, B and C, the markdown backend holds release regardless (`RDS425`). '
    'See **Release at class A, B and C is held** under [Where it stands](#where-it-stands).\n\n'
)
COMMAND_BLOCKS = (
    ('python3 tools/rds/rds_jira.py check-mapping jira.json',
     'python3 tools/rds/rds_jira.py snapshot jira.json --out jira-export --with-events'),
    ('python3 tools/rds/rds_notion.py check-mapping notion.json',
     'python3 tools/rds/rds_notion.py snapshot notion.json --out notion-export'),
    ('python3 tools/rds/rds_graph.py report --snapshot FILE --profile standalone --json',
     'python3 tools/rds/rds_impact.py analyse --snapshot FILE --records ID --json',
     'python3 tools/rds/rds_change.py check-cr --snapshot FILE --cr CR_ID --json',
     'python3 tools/rds/rds_audit.py check --jira-snapshot FILE --json',
     'python3 tools/rds/rds_audit.py check --notion-snapshot FILE --json'),
)
REPORT_ARGS = ('records', 'quality', '--roles', 'quality/roles.yml', '--project', 'AGENTS.md', '--report')
LINK = re.compile(r'\]\(([^ )]+)\)')
SCRIPT = re.compile(r'(?<![\w/])(?:(?:tools/rds|scripts)/[\w-]+\.(?:py|md))', re.I)


def tree(root):
    """Record bytes, including empty directories, without following symlinks."""
    result = {}
    for path in root.rglob('*'):
        if path.is_symlink():
            raise AssertionError(f'Unexpected symlink: {path}')
        result[path.relative_to(root)] = None if path.is_dir() else path.read_bytes()
    return result


def copy(source, destination):
    # Do not silently dereference a source link or import build artefacts.
    tree(source)
    shutil.copytree(source, destination, ignore=shutil.ignore_patterns('__pycache__'))


def compare_tree(root):
    return {path: value for path, value in tree(root).items() if '__pycache__' not in path.parts}


def text(path):
    return path.read_text(encoding='utf-8')


def codes(items):
    return {item['code'] for item in items}


def section(doc, level, title):
    marker = f'{level} {title}\n'
    if doc.splitlines(keepends=True).count(marker) != 1:
        raise AssertionError(f'Expected one {marker.strip()} heading')
    body = doc.split(marker, 1)[1]
    return re.split(r'^#{1,%d} ' % len(level), body, maxsplit=1, flags=re.M)[0]


def fixture_helper(name):
    # The fixture files add repository tools to sys.path at import. They must
    # not displace any of the just-imported copied modules.
    spec = importlib.util.spec_from_file_location(name, ROOT / 'tests' / (name + '.py'))
    if spec is None or spec.loader is None:
        raise AssertionError(f'Cannot load fixture helper {name}')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def deny_network(*args, **kwargs):
    raise AssertionError('Network access is not allowed in snapshot replay')


@contextmanager
def copied_readers(bundle):
    # Full discovery may already have loaded same-named repository modules.
    names = {path.stem for path in bundle.glob('*.py')}
    previous = {name: sys.modules.pop(name) for name in names if name in sys.modules}
    old_path = sys.path[:]
    old_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    sys.path[:] = [str(bundle)] + [entry for entry in old_path
                                   if not Path(entry).resolve().is_relative_to(ROOT)]
    try:
        jira = importlib.import_module('rds_jira')
        notion = importlib.import_module('rds_notion')
        for name in names.intersection(sys.modules):
            origin = sys.modules[name].__file__
            if not origin or not Path(origin).resolve().is_relative_to(bundle):
                raise AssertionError(f'{name} did not load from the copied bundle')
        helper_path = sys.path[:]
        helpers = (fixture_helper('test_jira_reader'), fixture_helper('test_notion_reader'))
        sys.path[:] = helper_path
        yield jira, notion, *helpers
    finally:
        for name in names:
            sys.modules.pop(name, None)
        sys.modules.update(previous)
        sys.path[:] = old_path
        sys.dont_write_bytecode = old_bytecode


class SkillSetTests(unittest.TestCase):
    @contextmanager
    def isolated(self, folders=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            bundle = root / 'tools/rds'
            if folders is None:
                copy(BUNDLE, bundle)
            else:
                # Already-prepared examples are fixtures; setup itself is not run.
                shutil.copytree(EXAMPLE, root, dirs_exist_ok=True)
                installed = root / '.agents/skills'
                for name in folders:
                    copy(SKILLS / name, installed / Path(name).name)
                source = installed / 'setup/scripts' if folders == START else BUNDLE
                self.assertFalse(bundle.exists())
                copy(source, bundle)
                self.assertEqual({p.name for p in installed.iterdir()},
                                 {Path(name).name for name in folders})
                for name in folders:
                    self.assertEqual(tree(installed / Path(name).name), compare_tree(SKILLS / name))
            self.assertEqual(tree(bundle), compare_tree(BUNDLE))
            yield root

    def run_tool(self, root, argv, status):
        script = root / argv[0]
        self.assertTrue(script.resolve().is_relative_to(root / 'tools/rds'), argv)
        self.assertTrue(script.is_file(), script)
        # Empty host credentials and no inherited environment or Python paths.
        result = subprocess.run([sys.executable, '-E', '-s', '-B', *argv], cwd=root,
                                env={}, capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, status, (argv, result.stdout, result.stderr))
        return result

    def collection(self, root, blocks, host, variant):
        is_jira = host == 'jira'
        commands = blocks[0 if is_jira else 1]
        partial = variant == 'second page 403'
        with copied_readers(root / 'tools/rds') as (jira, notion, jira_helper, notion_helper):
            if is_jira:
                module, constructor = jira, 'Jira'
                reader = jira_helper.JiraReader()
            else:
                module, constructor = notion, 'Notion'
                reader = notion_helper.NotionReader()
            try:
                reader.setUp()
                if is_jira:
                    mapping = jira_helper.fixture('mapping')
                    instance = reader.jira
                    if partial:
                        reader.replay.data['POST search/jql:next / 2'] = [403, {}]
                else:
                    mapping = reader.data['mapping']
                    instance = reader.notion
                    if variant == 'CR label only':
                        mapping['record_types']['cr'] = mapping['record_types'].pop('un')
                mapping_path = root / (host + '.json')
                mapping_path.write_text(json.dumps(mapping), encoding='utf-8')
                for command in commands:
                    _, _, *args = shlex.split(command)
                    args = [str(root / arg) if arg in (mapping_path.name, host + '-export') else arg
                            for arg in args]
                    if variant == 'no events' and args[0] == 'snapshot':
                        args.remove('--with-events')
                    # Even the failed-mapping fixture drives two separate CLI calls.
                    out, err = io.StringIO(), io.StringIO()
                    with ExitStack() as stack:
                        injected = stack.enter_context(patch.object(module, constructor, return_value=instance))
                        stack.enter_context(patch('socket.socket', side_effect=deny_network))
                        stack.enter_context(patch('socket.getaddrinfo', side_effect=deny_network))
                        stack.enter_context(redirect_stdout(out))
                        stack.enter_context(redirect_stderr(err))
                        status = module.main(args)
                    injected.assert_called_once_with()
                    self.assertEqual(status, int(partial), (args, out.getvalue(), err.getvalue()))
                    if args[0] == 'check-mapping':
                        checked = json.loads(out.getvalue())
                        self.assertIs(checked['complete'], not partial)
                        if partial:
                            self.assertIn('RDS700', codes(checked['gaps']))
                            self.assertIn('RDS700', err.getvalue())
                    elif partial:
                        for code in ('RDS700', 'RDS701'):
                            self.assertIn(code, err.getvalue())
                calls = reader.replay.calls if is_jira else reader.calls
                self.assertTrue(calls)
            finally:
                self.assertTrue(reader.doCleanups())
        output = root / (host + '-export')
        self.assertEqual({p.name for p in output.iterdir()}, {'snapshot.json', 'MANIFEST.sha256'})
        path = output / 'snapshot.json'
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        self.assertEqual((output / 'MANIFEST.sha256').read_bytes(),
                         (digest + '  snapshot.json\n').encode('ascii'))
        data = json.loads(raw)
        self.assertEqual(data['format'], 'rds-snapshot/1')
        self.assertIs(data['complete'], not partial)
        self.assertEqual(len(data['records']), 4 if partial else (8 if is_jira else 2))
        if not partial:
            self.assertEqual(len(data['events']), 8 if is_jira and variant != 'no events' else 0)
        return path

    def snapshot_matrix(self, blocks):
        # variant, input, record, CR, records, audit exit, audit diagnostics
        rows = (
            ('events', 'jira', 'DC-100001', 'DC-100008', 8, 0, ('RDS908', 'RDS916', 'RDS927', 'RDS929')),
            ('no events', 'jira', 'DC-100001', 'DC-100008', 8, 2, ('RDS926',)),
            ('last edit', 'notion', 'SW-1', 'CR-1', 2, 0, ('RDS928',)),
            ('CR label only', 'notion', 'SW-1', 'UN-1', 2, 0, ('RDS928',)),
            ('second page 403', 'jira', 'DC-100001', 'DC-100008', 4, 2, ('RDS926',)),
            ('wrong host flag', 'snapshots/design-control.json', 'DEMO-R', 'DEMO-N', 8, 2, ('RDS926',)),
            ('legacy result', 'jira-results/legacy-snapshot.json', 'DC-100001', 'DC-100008', 9, 0,
             ('RDS927', 'RDS929')),
        )
        for variant, source, rid, cr, count, audit_exit, audit_codes in rows:
            with self.subTest(variant=variant), self.isolated() as root:
                if '/' in source:
                    path = root / 'snapshot.json'
                    shutil.copyfile(FIXTURES / source, path)
                else:
                    path = self.collection(root, blocks, source, variant)
                before = tree(root)
                partial = variant == 'second page 403'
                passing_cr = variant in ('events', 'no events')
                notion = source == 'notion'
                replacements = {'FILE': str(path), 'ID': rid, 'CR_ID': cr,
                                'standalone': 'standalone' if notion else 'design-control'}
                reports = []
                for index, status in zip((0, 1, 2, 4 if notion else 3),
                                         (0, int(partial), int(not passing_cr), audit_exit)):
                    argv = [replacements.get(arg, arg) for arg in shlex.split(blocks[2][index])[1:]]
                    reports.append(json.loads(self.run_tool(root, argv, status).stdout))
                graph, impact, change, audit = reports
                self.assertIs(graph['complete'], not partial)
                self.assertEqual(graph['coverage_scope'], 'structural_only')
                self.assertEqual(graph['coverage']['records'], count)
                if not partial:
                    self.assertIn('RDS505', codes(graph['diagnostics']))
                    self.assertEqual(impact['direct'][0]['id'], rid)
                else:
                    self.assertIn('RDS821', codes(impact['unassessable']))
                if variant == 'wrong host flag':
                    self.assertEqual(graph['coverage']['requirements'], {'total': 2, 'covered': ['DEMO-R']})
                    self.assertEqual(graph['coverage']['tests_linked_to_nothing'], ['DEMO-T2'])
                if variant == 'legacy result':
                    self.assertEqual(graph['coverage']['tests']['total'], 4)
                self.assertIs(change['complete'], not partial)
                self.assertEqual(change['status'], 'pass' if passing_cr else 'hold')
                self.assertEqual(change['changed_records'], [])
                if passing_cr:
                    self.assertEqual(change['require'], 'authorised')
                    self.assertTrue(change['crs'][cr]['meets_requirement'])
                    self.assertIn('DC-100003', change['crs'][cr]['affects'])
                else:
                    expected = 'RDS809' if partial else ('RDS802' if variant == 'CR label only' else 'RDS801')
                    self.assertIn(expected, codes(change['findings']))
                    if variant == 'CR label only':
                        self.assertIsNone(change['crs'][cr]['approval'])
                        self.assertFalse(change['crs'][cr]['meets_requirement'])
                    else:
                        self.assertNotIn(cr, change['crs'])
                self.assertIs(audit['complete'], audit_exit == 0)
                self.assertLessEqual(set(audit_codes), codes(audit['findings']))
                if notion:
                    self.assertTrue(any('history is unassessable (last edit only)' in item['detail']
                                        for item in audit['findings'] if item['code'] == 'RDS928'))
                self.assertEqual(tree(root), before)

    def test_pinned_snapshot_matrix(self):
        # Independent of the public copy so regressions are visible in the red run too.
        self.snapshot_matrix(COMMAND_BLOCKS)

    def test_guide_commands_drive_snapshot_matrix(self):
        guide = text(GUIDE)
        snapshot = section(guide, '###', 'Check a snapshot')
        folders = section(guide, '###', 'Choose folders by task')
        blocks = tuple(tuple(body.splitlines()) for body in re.findall(r'^```sh\n(.*?)\n```$', snapshot, re.M | re.S))
        # An exact read-only allowlist before executing any command parsed from prose.
        self.assertEqual(blocks, COMMAND_BLOCKS)
        self.assertIn('Notion can show last edit details, not history.', snapshot)
        self.assertIn('Jira events from a live read or a snapshot made with `--with-events`. '
                      'Notion last edit only, not history.', guide)
        for limit in ('A checksum does not authenticate a source.',
                      'A partial export is evidence of gaps, not evidence that nothing is missing.',
                      'Structural coverage, not execution or effectiveness.',
                      'Not a complete safety analysis or a regulatory decision.',
                      'Jira attribution is not proof of authority, signature or exact revision.',
                      'Notion cannot establish approval.',
                      'These commands do not change the host.'):
            with self.subTest(limit=limit):
                self.assertIn(limit, snapshot)
        self.assertIn('`--cr` checks named requests without commits', guide)
        rows = re.findall(r'^\| [^|]+ \| ([^|]+) \| [^|]+ \|$', folders, re.M)
        self.assertEqual(tuple(tuple(re.findall(r'`([^`]+)`', row)) for row in rows[2:]),
                         (START, STATUS, IMPACT, SCANS))
        self.assertIn('> If a step needs a skill you cannot load, name it and the blocked step. '
                      'Ask for the matching folder to be installed. Do not invent its procedure, skip '
                      'the step or claim completion. For a typed command, tell the person what to type '
                      'once available. Never run it for them.', folders)
        self.snapshot_matrix(blocks)

    def test_readme_links_and_fixed_instructions(self):
        readme = text(ROOT / 'README.md')
        start = section(readme, '###', 'Start small')
        self.assertEqual(start, '\n' + START_SMALL)
        fixed = text(ROOT / 'spec/project-block.md')
        self.assertIn('\n' + TYPED + '\n', fixed)
        self.assertIn(TYPED + '\n', text(EXAMPLE / 'AGENTS.md'))
        snapshot = section(readme, '###', 'Check a Jira or Notion snapshot')
        self.assertIn('They do not approve work or clear a release.', snapshot)
        hand = readme.split('<summary><b>By hand</b></summary>', 1)[1].split('</details>', 1)[0]
        smallest = section(text(GUIDE), '##', 'The smallest path')
        for body, prefix, title in ((snapshot, 'docs/guide.md', 'Check a snapshot'),
                                    (hand, 'docs/guide.md', 'Choose folders by task'),
                                    (smallest, '', 'Check a snapshot'),
                                    (smallest, '', 'Choose folders by task')):
            anchor = '#' + title.lower().replace(' ', '-')
            self.assertIn(prefix + anchor, LINK.findall(body))
            section(text(GUIDE), '###', title)

    def check_local_files(self, root, slug):
        skill = root / '.agents/skills' / slug
        seen = set()
        pending = [skill / 'SKILL.md']
        while pending:
            path = pending.pop()
            if path in seen:
                continue
            seen.add(path)
            body = text(path)
            for link in LINK.findall(body):
                url = urlsplit(link)
                if url.scheme or url.netloc or not url.path:
                    continue
                target = (path.parent / unquote(url.path)).resolve()
                self.assertTrue(target.is_relative_to(skill) and target.is_file(),
                                f'Unresolved local path: {slug}/{path.relative_to(skill)} -> {link}')
                if target.suffix == '.md':
                    pending.append(target)
            for literal in SCRIPT.findall(body):
                base = skill if literal.startswith('scripts/') else root
                self.assertTrue((base / literal).is_file(), f'Unresolved script or guide: {slug} -> {literal}')

    def test_exact_folder_sets_and_local_dependencies(self):
        for folders in (START, PAIR, STATUS, IMPACT, SCANS, ASSESSMENT, PROBLEM):
            with self.subTest(folders=folders), self.isolated(folders) as root:
                for name in folders:
                    self.check_local_files(root, Path(name).name)
                bundle = root / 'tools/rds'
                for guide in ('RECORDS.md', 'ASSURANCE.md'):
                    self.assertEqual((bundle / guide).read_bytes(), (ROOT / 'spec' / guide.lower()).read_bytes())
                for preset in ('jira/generic.json', 'jira/design-control.json',
                               'jira/engineering-change.json', 'notion/generic.json'):
                    self.assertEqual((bundle / 'presets' / preset).read_bytes(),
                                     (ROOT / 'presets' / preset).read_bytes())
                if folders == PAIR:
                    self.assertEqual(list((root / '.agents/skills').rglob('validate.py')), [])
                    report, _ = self.report(root, 0)
                    self.assertEqual(report['records'], 12)
                if folders == START:
                    for entry in ENTRY_POINTS:
                        result = self.run_tool(root, ('tools/rds/' + entry + '.py', '-h'), 0)
                        self.assertIn('usage:', result.stdout)
                    result = self.run_tool(root, ('tools/rds/validate.py', 'project', 'AGENTS.md'), 0)
                    self.assertNotIn('Traceback', result.stderr)
                    result = self.run_tool(root, ('tools/rds/validate.py', 'hash', str(SW)), 0)
                    revision = re.search(r'^  revision: ([0-9a-f]{64})$', text(root / SW), re.M)
                    self.assertIsNotNone(revision)
                    self.assertEqual(result.stdout.strip(), revision[1])

    def report(self, root, status, *options):
        before = tree(root)
        result = self.run_tool(root, ('tools/rds/validate.py', *REPORT_ARGS, *options), status)
        report, end = json.JSONDecoder().raw_decode(result.stdout)
        self.assertEqual(report['coverage_scope'], 'structural_only')
        self.assertEqual(tree(root), before)
        return report, set(re.findall(r'^(?:warning|error)\s+(RDS\d+)\b', result.stdout[end:], re.M))

    def assert_release_held(self, root, *options, required=('RDS425',)):
        report, diagnostics = self.report(root, 1, '--release', *options)
        self.assertLessEqual(set(required), diagnostics)
        self.assertIn('SW-1', report['verified'])
        self.assertEqual(report['verification_acceptance']['state'], 'held')
        self.assertEqual(report['accepted_verification_results'], [])

    def test_start_small_and_status_keep_release_held(self):
        for folders in (START, STATUS):
            with self.subTest(folders=folders), self.isolated(folders) as root:
                before = tree(root)
                report, _ = self.report(root, 0)
                self.assertEqual(report['records'], 12)
                self.assertIn('SW-1', report['verified'])
                self.assert_release_held(root)
                self.assert_release_held(root, '--baseline', '7c2d1e0', required=('RDS425', 'RDS411'))
                self.assertEqual(tree(root), before)
        for safety_class in ('B', 'C', None):
            with self.subTest(safety_class=safety_class), self.isolated(STATUS) as root:
                block = root / 'AGENTS.md'
                block.write_text(text(block).replace('safety_class: A\n',
                                                     f'safety_class: {safety_class}\n' if safety_class else ''),
                                 encoding='utf-8')
                report, diagnostics = self.report(root, 0)
                self.assertEqual(report['records'], 12)
                if safety_class:
                    self.assert_release_held(root)
                else:
                    self.assertIn('RDS311', diagnostics)
                    _, release = self.report(root, 1, '--release')
                    self.assertIn('RDS402', release)

    def test_approval_negative_cases(self):
        for variant in ('author', 'body'):
            with self.subTest(variant=variant), self.isolated(START) as root:
                record = root / SW
                original = text(record)
                if variant == 'author':
                    record.write_text(original.replace('  by: carol\n', '  by: bob\n'), encoding='utf-8')
                    _, diagnostics = self.report(root, 1)
                    self.assertIn('RDS216', diagnostics)
                else:
                    record.write_text(original + '\nbody change\n', encoding='utf-8')
                    report, diagnostics = self.report(root, 0)
                    self.assertLessEqual({'RDS218', 'RDS222'}, diagnostics)
                    self.assertIn('SW-1', report['stale_approvals'])
                    self.assertTrue(report['suspect_approvals'])

    def test_impact_only_writes_a_local_note(self):
        with self.isolated(IMPACT) as root:
            before = tree(root)
            result = self.run_tool(root, ('tools/rds/rds_impact.py', 'analyse', '--records-dir', 'quality',
                                          '--roles', 'quality/roles.yml', '--project', 'AGENTS.md',
                                          '--records', 'SW-1', '--json', '--note', 'impact.md'), 0)
            self.assertEqual(json.loads(result.stdout)['direct'][0]['id'], 'SW-1')
            after = tree(root)
            self.assertTrue(after.pop(Path('impact.md')))
            self.assertEqual(after, before)

    def test_extraction_shape_is_not_coverage(self):
        for variant, status, diagnostic in (('proposal', 0, 'RDS222'), ('no anchor', 1, 'RDS212'),
                                             ('wrong status', 1, 'RDS204')):
            with self.subTest(variant=variant), self.isolated(SCANS) as root:
                record = root / SW
                start, meta, body = text(record).split('---\n', 2)
                meta = re.sub(r'^approval:\n(?:  .*\n)+', '', meta, flags=re.M)
                meta = meta.replace('status: approved', 'status: ' + ('proposed' if variant == 'wrong status' else 'draft'))
                meta += 'claims:\n  statement: proposed\norigin: extraction\n'
                if variant != 'no anchor':
                    meta += 'anchor: display\n'
                meta += 'anchor_hash: ' + hashlib.sha256(b'display').hexdigest() + '\ncommit: 7c2d1e0\n'
                self.assertNotRegex(body, r'(?im)^#+ .*coverage')
                record.write_text('---\n'.join((start, meta, body)), encoding='utf-8')
                _, diagnostics = self.report(root, status)
                self.assertIn(diagnostic, diagnostics)

    def test_missing_preset_and_reference_do_not_use_fallback(self):
        with self.isolated() as root:
            probe = ("import sys; sys.path.insert(0, 'tools/rds'); import rds_hosts; "
                     "print(rds_hosts.PRESETS.resolve()); "
                     "rds_hosts.expand_mapping({'extend': 'design-control', 'project': 'DC'}, 'jira')")
            args = [sys.executable, '-I', '-B', '-c', probe]
            result = subprocess.run(args, cwd=root, env={}, capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(Path(result.stdout.strip()), root / 'tools/rds/presets')
            (root / 'tools/rds/presets/jira/design-control.json').unlink()
            copy(ROOT / 'presets', root / 'tools/presets')
            (root / 'jira.json').write_text(json.dumps({'extend': 'design-control', 'project': 'DC'}),
                                            encoding='utf-8')
            result = self.run_tool(root, ('tools/rds/rds_jira.py', 'check-mapping', 'jira.json'), 2)
            self.assertIn('RDS702', result.stderr)
        with self.isolated(START) as root:
            (root / '.agents/skills/traceability/references/example.json').unlink()
            with self.assertRaisesRegex(AssertionError, r'Unresolved local path: traceability/references/[^ ]+ -> example\.json'):
                self.check_local_files(root, 'traceability')

    def test_conditional_handoffs_are_instructions_not_local_files(self):
        for folders, slug, step, fragments, missing in (
                (PROBLEM, 'problem-resolution', 2,
                 ('Assess safety relevance with `risk` straight away, whether or not the problem can be reproduced',
                  'flag it now for the person who decides on vigilance reporting'), 'risk'),
                (ASSESSMENT, 'gap-assessment', 1,
                 ('Record the route as a `DEC` record that a person approves with `/approve`',
                  'The route is an approved `DEC` record'), 'approve'),
                (IMPACT, 'impact', 9,
                 ('against the reclassification triggers in the `CLS` record',
                  'If one fires, tell the user to run `/intake` before anything else.'), 'intake'),
                (START, 'setup', 5,
                 ('Confirm QMS approval for agent use on this product', 'Record the approval reference or stop.',
                  "QA/RA owner's answer are recorded, or setup stops."), None),
                (START, 'traceability', 7, ('Never invent a plausible parent to close one.',), None),
                (START, 'approve', 3,
                 ('For host enforcement, require a current authorised host decision bound to the exact content.',
                  'If the host decision is unavailable, hold that authorisation claim.'), None)):
            with self.subTest(slug=slug), self.isolated(folders) as root:
                installed = root / '.agents/skills'
                body = text(installed / slug / 'SKILL.md')
                process = section(body, '##', 'Process')
                instruction = re.search(rf'^{step}\. (.*?)(?=\n\d+\. |\Z)', process, re.M | re.S)
                self.assertIsNotNone(instruction)
                for fragment in fragments:
                    self.assertIn(fragment, instruction[1])
                if missing:
                    self.assertFalse((installed / missing).exists())
                if slug == 'problem-resolution':
                    self.assertIn('neighbours: [risk, impact]', body)
                if slug == 'gap-assessment':
                    self.assertIn('neighbours: [design-inputs-from-code, requirements]', body)
                if slug == 'setup':
                    self.assertIn(TYPED, body)
                if slug == 'approve':
                    self.assertIn('Recording an approval for someone else.', body)

    def test_scan_instructions_keep_coverage_and_handoffs_visible(self):
        with self.isolated(SCANS) as root:
            installed = root / '.agents/skills'
            checks = (
                ('the paths in scope, the paths excluded', 'an anchor, an anchor hash',
                 'the product owner confirms the intended behaviour', 'Feed confirmed candidates into requirements'),
                ('Pin the scan as in `design-inputs-from-code`', 'Each location has an anchor.',
                 'questions on severity, probability and clinical context', 'Hand candidates to the broader `risk` analysis'),
                ('Record the command, its version, the date and the commit.',
                 'A human reviews each anomaly.', 'with the evaluation gaps named',
                 'Inventory coverage and evaluation handoffs are explicit and version-bound.'),
            )
            for name, fragments in zip(SCANS, checks):
                slug = Path(name).name
                body = text(installed / slug / 'SKILL.md')
                self.assertIn(f'Run this only when a person types `/{slug}`.', body)
                process = section(body, '##', 'Process')
                self.assertIn('the files read, the paths not read and a coverage figure', process)
                self.assertIn('Draw no complete or ready conclusion about anything outside what was read.', process)
                for fragment in fragments:
                    self.assertIn(fragment, process)
