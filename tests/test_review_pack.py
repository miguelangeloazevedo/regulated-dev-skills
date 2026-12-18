"""Exercise the review pack against disposable Git repositories."""
import csv
from copy import deepcopy
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / 'tools/rds_review_pack.py'
REGISTER = Path('assurance/regulatory-review.json')
SCRATCH = os.environ.get('TMPDIR')


def run(*args, cwd=ROOT, check=True):
    return subprocess.run(args, cwd=cwd, check=check, capture_output=True, text=True)


class ReviewPackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            archived = subprocess.run(['git', 'archive', 'HEAD'], cwd=ROOT, capture_output=True)
        except FileNotFoundError:
            raise unittest.SkipTest('needs git')
        temporary = tempfile.TemporaryDirectory(dir=SCRATCH)
        cls.addClassCleanup(temporary.cleanup)
        cls.base = Path(temporary.name)
        cls.repo = cls.base / 'repo'
        cls.repo.mkdir()
        if archived.returncode == 0:
            with tarfile.open(fileobj=io.BytesIO(archived.stdout)) as archive:
                archive.extractall(cls.repo)
        else:
            # An unpacked release archive is not a Git checkout: copy its files instead.
            shutil.copytree(ROOT, cls.repo, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns('.git', '__pycache__'))
        cls.git('init', '--quiet')
        cls.git('add', '.')
        cls.commit('Archive fixture')
        cls.baseline = cls.git('rev-parse', 'HEAD')
        cls.register = json.loads((cls.repo / REGISTER).read_text(encoding='utf-8'))
        cls.template = None

    def setUp(self):
        self.out = self.base / self._testMethodName / 'pack'
        self.addCleanup(self.git, 'reset', '--hard', '--quiet', self.baseline)

    @classmethod
    def git(cls, *args):
        return run('git', *args, cwd=cls.repo).stdout.strip()

    @classmethod
    def commit(cls, message):
        cls.git('-c', 'user.name=Review Fixture', '-c', 'user.email=fixture@example.org',
                '-c', 'commit.gpgsign=false', 'commit', '--quiet', '-m', message)

    def cli(self, command, *args, root=None):
        return run(sys.executable, str(TOOL), command, '--root', str(root or self.repo),
                   *args, check=False)

    def build(self):
        result = self.cli('build', '--out', str(self.out))
        self.assertEqual(result.returncode, 0, result.stderr)
        md = (self.out / 'review-pack.md').read_text(encoding='utf-8')
        worksheet = json.loads((self.out / 'worksheet.json').read_text(encoding='utf-8'))
        return md, worksheet

    def test_build_parts_and_inventory(self):
        md, ws = self.build()
        parts = ['Register entries', 'Skills', 'Flags', 'How to record decisions']
        positions = [md.index(f'## Part {i}: {part}') for i, part in enumerate(parts, 1)]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(ws['format'], 'rds-review-worksheet/1')
        self.assertEqual(ws['revision'], self.git('rev-parse', 'HEAD'))
        self.assertIn(ws['revision'], md)
        self.assertRegex(md, r'Build date \(UTC\): \d{4}-\d{2}-\d{2}')
        self.assertEqual(ws['reviewer'], dict.fromkeys(('name', 'role', 'competence_evidence')))
        self.assertEqual([(x['id'], x['bindings']) for x in ws['entries']],
                         [(x['id'], x['bindings']) for x in self.register['items']])
        self.assertEqual(ws['entries'][0]['decision'], None)
        self.assertEqual([x['path'] for x in ws['skills']], [
            p.relative_to(self.repo).as_posix()
            for group in ('gates', 'regulated', 'lifecycle', 'extraction')
            for p in sorted(self.repo.glob(f'skills/{group}/*/SKILL.md'))
        ])
        for item in self.register['items']:
            self.assertIn('### ' + item['id'] + '\n', md)
            for binding in item['bindings']:
                self.assertIn(f"`{binding['path']}`: `{binding['sha256']}` (current)", md)
        for skill in ws['skills']:
            self.assertIn('### ' + skill['name'] + '\n', md)
            self.assertRegex(skill['sha256'], r'^[0-9a-f]{64}$')
        self.assertIn('qualification-and-classification', md[positions[1]:positions[2]])
        self.assertIn('not in the priority register', md[positions[1]:positions[2]])

    def test_build_refuses_dirty_and_non_work_tree(self):
        source = self.repo / 'spec/approval.md'
        with source.open('a', encoding='utf-8') as stream:
            stream.write('\nDirty.\n')
        for root, message in ((self.repo, 'tracked'), (self.base, 'git work tree')):
            with self.subTest(root=root):
                result = self.cli('build', '--out', str(self.out), root=root)
                self.assertEqual(2, result.returncode, result.stderr)
                self.assertIn(message, result.stderr)
                self.assertFalse(self.out.exists())
        self.git('add', 'spec/approval.md')
        self.assertEqual(2, self.cli('build', '--out', str(self.out)).returncode)

    def test_build_flags_from_controlled_committed_edits(self):
        intake = self.repo / 'skills/gates/intake/SKILL.md'
        with intake.open('a', encoding='utf-8') as stream:
            stream.write('\nISO/TR 24971:2020 adds guidance.\n')
        setup = self.repo / 'skills/gates/setup/SKILL.md'
        text = setup.read_text(encoding='utf-8').replace('sources: [', 'sources: ["EHDS", ')
        setup.write_text(text, encoding='utf-8')
        spec = self.repo / 'spec/approval.md'
        with spec.open('a', encoding='utf-8') as stream:
            stream.write('\nCompare IEC 62304:2006 and IEC 82304-1.\n')
        source = self.repo / 'skills/extraction/gap-assessment/SKILL.md'
        fixture = source.parent.parent / 'unbound-fixture' / 'SKILL.md'
        fixture.parent.mkdir()
        original = source.read_text(encoding='utf-8')
        fixture.write_text(original.replace('name: gap-assessment', 'name: unbound-fixture', 1), encoding='utf-8')
        self.git('add', str(intake), str(setup), str(spec), str(fixture))
        self.commit('Exercise review flags')
        md, _ = self.build()
        flags = md.split('## Part 3: Flags')[1].split('## Part 4:')[0]
        for code, detail in (('F1', r'intake.*ISO/TR 24971'), ('F2', r'setup.*EHDS'),
                             ('F3', r'qualification-and-classification.*intake'),
                             ('F4', r'unbound-fixture.*not in the priority register'),
                             ('F5', r'IEC 62304.*2006, 2006\+A1:2015')):
            with self.subTest(flag=code):
                self.assertRegex(flags, rf'(?m)^- {code} .*{detail}')
        self.assertNotRegex(flags, r'(?m)^- F5 .*IEC 82304-1')
        self.assertIn(f"`{REGISTER.parent.parent / 'skills/gates/intake/SKILL.md'}`: `"
                      + self.register['items'][0]['bindings'][0]['sha256'] + '` (changed)', md)

    def test_csv_quotes_and_locators_round_trip(self):
        path = 'skills/gates/intake/SKILL.md'
        source = self.repo / path
        text = source.read_text(encoding='utf-8')
        added = ('\nIEC 62304 applies to a "café", with care. ISO 14971 also applies.\n'
                 'This statement wraps\nonto the line with IEC 62304.\n\n'
                 '- GDPR applies. MDR applies too.\n'
                 '| IVDR applies. | MDR applies too. |\n'
                 '~~~markdown\nCyber Resilience Act in an example.\n~~~\n'
                 '        MDCG 2099-1 in indented code.\n')
        source.write_text(text + added, encoding='utf-8')
        self.git('add', path)
        self.commit('Exercise citation extraction')
        self.build()
        with (self.out / 'citations.csv').open(encoding='utf-8', newline='') as stream:
            reader = csv.DictReader(stream)
            fields, rows = reader.fieldnames, list(reader)
        self.assertEqual(fields, ['kind', 'id', 'file', 'line', 'family', 'sentence'])
        output = io.StringIO(newline='')
        writer = csv.DictWriter(output, fields)
        writer.writeheader()
        writer.writerows(rows)
        self.assertEqual((self.out / 'citations.csv').read_bytes(), output.getvalue().encode())
        intake = [row for row in rows if row['kind'] == 'skill' and row['id'] == 'intake']
        sentences = [row['sentence'] for row in intake]
        self.assertIn('IEC 62304 applies to a "café", with care.', sentences)
        self.assertIn('ISO 14971 also applies.', sentences)
        self.assertIn('This statement wraps onto the line with IEC 62304.', sentences)
        for sentence in ('- GDPR applies. MDR applies too.', '| IVDR applies. | MDR applies too. |'):
            self.assertEqual(sentences.count(sentence), 1)
        self.assertFalse(any('in an example' in s or 'in indented code' in s for s in sentences))
        line = next(row['line'] for row in intake if row['sentence'].startswith('This statement wraps'))
        self.assertIn('This statement wraps', (text + added).splitlines()[int(line) - 1])
        self.assertTrue(any(row['kind'] == 'register' and row['id'] == '62304-5.2.3'
                            and row['sentence'] == '| 5.2 requirements analysis | 5.2.3 |'
                            and row['family'] == 'IEC 62304' for row in rows))

    def test_all_repository_source_titles_map_to_a_family(self):
        self.build()
        sys.path.insert(0, str(ROOT / 'tools'))
        self.addCleanup(sys.path.remove, str(ROOT / 'tools'))
        from rds_review_pack import families
        from rds_yaml import parse, split_frontmatter

        for path in self.repo.glob('skills/*/*/SKILL.md'):
            metadata = parse(split_frontmatter(path.read_text(encoding='utf-8'))[0])['metadata']
            for source in metadata['sources']:
                self.assertTrue(families(source), source)
        for item in self.register['items']:
            for source in item['sources']:
                self.assertTrue(families(source['title']), source['title'])

    def fill(self):
        if self.template is None:
            _, type(self).template = self.build()
        worksheet = deepcopy(self.template)
        self.out.mkdir(parents=True, exist_ok=True)
        worksheet['reviewer'].update(name='A. Reviewer', role='QA/RA lead')
        worksheet['entries'][0].update(decision='accept', conclusion='Checked against the source.',
                                       evidence='https://example.org/review/1', reviewed_on='2025-01-02')
        return worksheet

    def apply(self, worksheet, *options):
        path = self.out / 'worksheet.json'
        path.write_text(json.dumps(worksheet), encoding='utf-8')
        return self.cli('apply', '--worksheet', str(path), *options)

    def test_apply_dry_run_prints_declarations_and_skill_summary(self):
        worksheet = self.fill()
        skill = worksheet['skills'][0]
        skill.update(decision='change', comments='Maintainer note')
        result = self.apply(worksheet)
        self.assertEqual(0, result.returncode, result.stderr)
        payload = json.loads(result.stdout)
        entry = worksheet['entries'][0]
        self.assertEqual(payload['reviews'], [{
            'id': entry['id'], 'review': {'status': 'completed', 'kind': 'human',
                                         'by': 'A. Reviewer (QA/RA lead)', 'on': entry['reviewed_on'],
                                         'revision': worksheet['revision'], 'evidence': entry['evidence'],
                                         'conclusion': 'Accepted: ' + entry['conclusion']},
        }])
        self.assertIn(skill, payload['skills'])
        self.assertEqual('', self.git('status', '--porcelain'))

    def test_apply_write_records_all_outcomes_and_only_changes_register(self):
        worksheet = self.fill()
        for index, decision in enumerate(('change', 'withhold'), 1):
            worksheet['entries'][index].update(worksheet['entries'][0],
                                               id=self.register['items'][index]['id'],
                                               bindings=self.register['items'][index]['bindings'], decision=decision)
        worksheet['entries'][3]['decision'] = 'not-reviewed'
        worksheet['skills'][0]['decision'] = 'accept'
        result = self.apply(worksheet, '--write')
        self.assertEqual(0, result.returncode, result.stderr)
        updated = json.loads((self.repo / REGISTER).read_text(encoding='utf-8'))
        self.assertEqual(updated['items'][3:], self.register['items'][3:])
        for item, prefix in zip(updated['items'], ('Accepted:', 'Changes required:', 'Withheld:')):
            self.assertEqual(item['review']['status'], 'completed')
            self.assertTrue(item['review']['conclusion'].startswith(prefix))
        self.assertEqual(str(REGISTER), self.git('diff', '--name-only'))
        validation = run(sys.executable, 'tools/rds_assurance.py', 'validate', cwd=self.repo)
        self.assertEqual(json.loads(validation.stdout)['findings'], [])

    def assert_refuses(self, worksheet, message):
        original = (self.repo / REGISTER).read_bytes()
        result = self.apply(worksheet, '--write')
        self.assertEqual(2, result.returncode, result.stdout)
        self.assertIn(message, result.stderr)
        self.assertEqual(original, (self.repo / REGISTER).read_bytes())

    def test_apply_refuses_bad_revision(self):
        worksheet = self.fill()
        worksheet['revision'] = 'HEAD'
        self.assert_refuses(worksheet, 'revision')

    def test_apply_refuses_different_bindings_even_for_not_reviewed(self):
        worksheet = self.fill()
        worksheet['entries'][-1].update(decision='not-reviewed', bindings=[])
        self.assert_refuses(worksheet, 'bindings')

    def test_apply_refuses_changed_bound_file(self):
        worksheet = self.fill()
        bound = self.repo / worksheet['entries'][0]['bindings'][0]['path']
        with bound.open('a', encoding='utf-8') as stream:
            stream.write('\nDifferent content.\n')
        self.assert_refuses(worksheet, 'no longer matches')

    def test_apply_refuses_missing_name_or_role(self):
        worksheet = self.fill()
        for key in ('name', 'role'):
            with self.subTest(key=key):
                original = worksheet['reviewer'][key]
                worksheet['reviewer'][key] = ' '
                self.assert_refuses(worksheet, key)
                worksheet['reviewer'][key] = original

    def test_apply_refuses_missing_or_invalid_decision_evidence(self):
        worksheet = self.fill()
        entry = worksheet['entries'][0]
        for key, value in (('conclusion', ''), ('reviewed_on', None), ('reviewed_on', '20250102'),
                           ('reviewed_on', '2025-02-29'), ('evidence', None),
                           ('evidence', 'https://user:pass@example.org/review')):
            with self.subTest(key=key, value=value):
                original = entry[key]
                entry[key] = value
                self.assert_refuses(worksheet, key)
                entry[key] = original

    def test_apply_refuses_unknown_entry(self):
        worksheet = self.fill()
        worksheet['entries'][0]['id'] = 'does-not-exist'
        self.assert_refuses(worksheet, 'does-not-exist')

    def test_apply_refuses_unknown_entry_or_skill_decision(self):
        worksheet = self.fill()
        for kind in ('entries', 'skills'):
            with self.subTest(kind=kind):
                row = worksheet[kind][0]
                original, row['decision'] = row['decision'], 'approved'
                self.assert_refuses(worksheet, 'decision')
                row['decision'] = original

    def test_apply_write_restores_exact_original_after_validation_failure(self):
        worksheet = self.fill()
        (self.repo / 'assurance/support.json').write_text('{}\n', encoding='utf-8')
        self.assert_refuses(worksheet, 'ASSURANCE_INPUT')
