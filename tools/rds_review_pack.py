"""Prepare revision-bound material and record human regulatory review declarations."""
import argparse
import bisect
import csv
import hashlib
import html
import json
from collections import defaultdict
from datetime import date, datetime, timezone
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

from rds_assurance import _public_ref, validate_bundle
from rds_yaml import YamlError, parse, split_frontmatter


REGISTER = 'assurance/regulatory-review.json'
FORMAT = 'rds-review-worksheet/1'
GROUPS = ('gates', 'regulated', 'lifecycle', 'extraction')
FIELDS = ('kind', 'id', 'file', 'line', 'family', 'sentence')

# Fixed aliases, applied equally to prose and source titles. Boundaries keep
# identifiers such as IEC 60601-1-2 distinct from IEC 60601-1.
STANDARD = {
    'ISO 13485': r'ISO\s+13485',
    'ISO 14971': r'ISO\s+14971',
    'ISO/TR 24971': r'ISO\s*/\s*TR\s+24971',
    'IEC 62304': r'(?:IEC|EN)\s+62304',
    'IEC 62366-1': r'IEC\s+62366-1',
    'IEC 82304-1': r'IEC\s+82304-1',
    'IEC 81001-5-1': r'IEC\s+81001-5-1',
    'IEC 60601-1': r'IEC\s+60601-1',
    'IEC 60812': r'IEC\s+60812',
    'IEC 61025': r'IEC\s+61025',
    'EN 18286': r'EN\s+18286',
}
GUIDANCE = {
    'FDA Computer Software Assurance': r'Computer Software Assurance(?: for Production and Quality Management System Software| guidance)?|FDA\s+CSA(?:\s+guidance)?',
    'FDA Human Factors': r'Applying Human Factors and Usability Engineering to Medical Devices|human factors guidance',
    'FDA 510(k) Software Changes': r'Deciding When to Submit a 510\(k\) for a Software Change to an Existing Device',
    'FDA Cybersecurity': r'Cybersecurity in Medical Devices|premarket cybersecurity guidance|FDA cyber(?:security)? guidance',
    'FDA Clinical Decision Support': r'Clinical Decision Support Software|CDS guidance',
    'FDA Device Software Submissions': r'Content of Premarket Submissions for Device Software Functions|device software submission guidance',
    'FDA AI Device Software Lifecycle': r'AI-enabled device software functions lifecycle guidance',
    'FDA Predetermined Change Control Plans': r'FDA\s+PCCP(?:\s+guidance)?|(?:predetermined change control plan|PCCP)(?:\s*\(PCCP\))? guidance',
    'FDA Data Integrity': r'(?:FDA\s+)?Data Integrity (?:Q&A|and Compliance With Drug CGMP)',
}
ALIASES = {
    **STANDARD,
    'MDR': r'MDR|Medical Device Regulation|2017/745',
    'IVDR': r'IVDR|In Vitro Diagnostic(?: Medical Device)? Regulation|2017/746',
    'AI Act': r'AI Act|Artificial Intelligence Act|2024/1689',
    'GDPR': r'GDPR|General Data Protection Regulation|2016/679',
    'CRA': r'CRA|Cyber Resilience Act|2024/2847',
    'EHDS': r'EHDS|European Health Data Space|2025/327',
    'MDCG': r'MDCG(?:\s+\d{4}-\d+)?',
    '21 CFR': r'21\s+CFR|Part\s+11|QMSR|Quality Management System Regulation',
    'FD&C Act': r'FD(?:&|&amp;)C Act|Federal Food, Drug, and Cosmetic Act',
    'IMDRF': r'IMDRF(?:\s+N\d+)?|International Medical Device Regulators Forum',
    'IEC SC 62A project dashboard': r'IEC SC 62A(?: project)? dashboard',
    'EU Product Liability Directive': r'Product Liability Directive|2024/2853|85/374/EEC',
    'EU Decision 2026/2274': r'2026/2274',
    'EU Regulation 2026/1744': r'2026/1744',
    'MHRA GxP Data Integrity': r'MHRA GxP data integrity',
    **GUIDANCE,
}
PATTERNS = {name: re.compile(r'(?<![\w/])(?:' + alias + r')(?![\w/-])', re.I)
            for name, alias in ALIASES.items()}
STANDARD_EDITION = r'\d{4}(?:\s*\+\s*A\d+:\d{4})*'
LOCATOR = re.compile(
    r'\b(?:art(?:icle)?\.?\s+\d+(?:\([a-z0-9]+\))*|annex\s+[ivxlcdm]+|rule\s+\d+|'
    r'\d{3}\([a-z0-9]+\)|\d+(?:\.\d+)+(?:\s+[a-z]\)|\([a-z0-9]+\))?|'
    r'[IVX]+\.[A-Z]|(?<=Sections\s)[IVX]+)\b(?!\.\d)|'
    r'\b(?:art(?:icle)?\.?\s+)?\d+(?:\.\d+)*\([a-z0-9]+\)(?!\w)', re.I)
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')
LIST = re.compile(r'^( {0,3})(?:[-+*]|\d+[.)])\s+')
TABLE_RULE = re.compile(r'^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$')
SENTENCE_BREAK = re.compile(r'[.!?][\'\"”’]*(?=\s+[*_`\'\"“‘(]*[A-Z0-9])')
ABBREVIATION = re.compile(r'(?:\b(?:e\.g|i\.e|etc|vs|rev|no|art|sec|fig|mr|dr)\.|\b[A-Z]\.)$', re.I)


def families(text):
    return {name for name, pattern in PATTERNS.items() if pattern.search(text)}


def paragraph_sentences(lines):
    text = ' '.join(text for _, text in lines)
    offsets = []
    offset = 0
    for _, row in lines:
        offsets.append(offset)
        offset += len(row) + 1
    start = 0
    for match in SENTENCE_BREAK.finditer(text):
        end = match.end()
        if ABBREVIATION.search(text[:end]):
            continue
        yield lines[bisect.bisect_right(offsets, start) - 1][0], text[start:end]
        start = end + len(text[end:]) - len(text[end:].lstrip())
    if start < len(text):
        yield lines[bisect.bisect_right(offsets, start) - 1][0], text[start:]


def sentences(text, offset=0):
    """Yield source line and excerpt; keep list items and table rows intact."""
    lines = text.splitlines()
    paragraph, item = [], []
    fence, item_indent, table = None, 0, False
    for index, raw in enumerate(lines):
        line, stripped = index + offset + 1, raw.strip()
        marker = FENCE.match(raw)
        if fence is not None:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = None
            continue
        bullet = LIST.match(raw)
        indent = len(raw) - len(raw.lstrip(' '))
        if item:
            if stripped and not bullet and not marker and item_indent <= indent < item_indent + 4:
                item.append((line, stripped))
                continue
            yield item[0][0], ' '.join(part for _, part in item)
            item = []
        table = bool('|' in raw and (table or stripped.startswith('|') or
                     (index + 1 < len(lines) and TABLE_RULE.fullmatch(lines[index + 1]))))
        indented_code = raw.startswith('\t') or (indent >= 4 and not paragraph)
        heading = re.match(r'^#{1,6}\s', stripped)
        if stripped and not (marker or bullet or table or indented_code or heading):
            paragraph.append((line, stripped))
            continue
        if paragraph:
            yield from paragraph_sentences(paragraph)
            paragraph = []
        if marker:
            fence = marker[1]
        elif bullet:
            item = [(line, stripped)]
            item_indent = bullet.end()
        elif heading or (table and not TABLE_RULE.fullmatch(raw)):
            yield line, stripped
    if item:
        yield item[0][0], ' '.join(part for _, part in item)
    if paragraph:
        yield from paragraph_sentences(paragraph)


def git(root, *args):
    return subprocess.run(['git', '--no-optional-locks', *args], cwd=root,
                          capture_output=True, text=True, encoding='utf-8', check=True).stdout


def tracked_revision(root):
    try:
        inside = git(root, 'rev-parse', '--is-inside-work-tree').strip()
        if inside != 'true' or git(root, 'rev-parse', '--show-prefix').strip():
            raise ValueError('--root must be the root of a git work tree.')
        revision = git(root, 'rev-parse', 'HEAD').strip()
        status = git(root, 'status', '--porcelain', '--untracked-files=no', '--ignore-submodules=none')
        paths = set(git(root, 'ls-tree', '-r', '-z', '--name-only', revision).split('\0')) - {''}
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError('--root must be a git work tree with a committed HEAD.') from exc
    if status:
        raise ValueError('The git work tree has uncommitted changes to tracked files.')
    return revision, paths


def local_file(root, name):
    relative = Path(name)
    path = (root / relative).resolve()
    if relative.is_absolute() or '..' in relative.parts or not path.is_relative_to(root):
        raise ValueError(f'File path is outside the repository: {name}')
    return path


def digest(root, path):
    return hashlib.sha256(local_file(root, path).read_bytes()).hexdigest()


def plain(value):
    return html.escape(str(value) if value is not None else 'null', quote=False)


def source_match(source):
    title, locator = source['title'], source['locator']
    family = families(title)
    aliases = [re.escape(title), re.escape(locator)]
    if title == '21 CFR Part 11':
        aliases.append(r'Part\s+11')
        title_families = set()
    else:
        title_families = family
    aliases.extend(re.escape(m[0]) for m in LOCATOR.finditer(locator))
    # The register uses clause ranges such as 5.8.1-5.8.8. Include the interior clauses.
    for match in re.finditer(r'\b((?:\d+\.)+)(\d+)\s*[-–]\s*\1(\d+)\b', locator):
        first, last = int(match[2]), int(match[3])
        if 0 <= last - first <= 100:
            aliases.extend(re.escape(match[1] + str(i)) for i in range(first, last + 1))
    pattern = re.compile(r'(?<![\w.])(?:' + '|'.join(aliases) + r')(?!\w|\.\d)', re.I)
    return family, title_families, pattern


def register_part(root, tracked, items, rows, flags):
    lines = ['## Part 1: Register entries', '']
    membership = defaultdict(list)
    for entry in items:
        ident = entry['id']
        lines.extend([f'### {ident}', '', f"**Scope:** {plain(entry['scope'])}", '',
                      f"**Basis:** {plain(entry['basis'])}", '',
                      '**Jurisdictions:** ' + (', '.join(entry.get('jurisdictions', [])) or 'not specified'), '',
                      '**Sources:**', ''])
        matchers = []
        for source in entry['sources']:
            lines.append('- ' + '; '.join(f'{key}: {plain(source[key])}'
                                          for key in ('title', 'edition', 'locator', 'authority')))
            matchers.append(source_match(source))
        for binding in entry['bindings']:
            path, recorded = binding['path'], binding['sha256']
            try:
                current = path in tracked and digest(root, path) == recorded
            except OSError:
                current = False
            state = 'current' if current else 'changed'
            if not current:
                flags['F3'].append(f'{ident}: `{path}` binding changed.')
            parts = Path(path).parts
            if len(parts) >= 4 and parts[0] == 'skills':
                skill_path = '/'.join((*parts[:3], 'SKILL.md'))
                if ident not in membership[skill_path]:
                    membership[skill_path].append(ident)
            lines.extend(['', f'`{path}`: `{recorded}` ({state})', ''])
            if path not in tracked or not local_file(root, path).is_file():
                lines.append('Bound file unavailable at this revision.')
                continue
            text = local_file(root, path).read_text(encoding='utf-8')
            if path.endswith('/SKILL.md'):
                _, text, offset = split_frontmatter(text)
                offset += 1  # Include the closing delimiter in the original line numbers.
            else:
                offset = 0
            count = 0
            for line, sentence in sentences(text, offset):
                mentioned = families(sentence)
                related = set()
                for family, title_families, pattern in matchers:
                    if mentioned & title_families or pattern.search(sentence):
                        related.update(family)
                if not related:
                    continue
                if count < 12:
                    lines.append(excerpt(path, line, sentence))
                rows.append(('register', ident, path, line, '; '.join(sorted(mentioned | related)), sentence))
                count += 1
            if not count:
                lines.append('No matching excerpts.')
        lines.extend(['', '**Decision:** ____________________', ''])
    return lines, membership


def excerpt(path, line, sentence):
    return f'- `{path}:{line}`: {plain(sentence)}'


def skill_part(root, tracked, membership, rows, flags):
    lines, skills = ['## Part 2: Skills', ''], []
    for group in GROUPS:
        paths = sorted(path for path in tracked if re.fullmatch(rf'skills/{group}/[^/]+/SKILL\.md', path))
        for path in paths:
            front, body, offset = split_frontmatter(local_file(root, path).read_text(encoding='utf-8'))
            document = parse(front)
            name, metadata = document['name'], document['metadata']
            skills.append(dict(name=name, path=path, sha256=digest(root, path), decision=None, comments=None))
            lines.extend([f'### {name}', '', f'**Path:** `{path}`', '', f'**Group:** {group}', ''])
            for key in ('status', 'reviewed_by', 'as_of'):
                lines.extend([f'**{key}:** {plain(metadata.get(key))}', ''])
            bound = membership.get(path, [])
            label = ', '.join(bound) if bound else 'not in the priority register'
            lines.extend([f'**Priority register:** {label}', '', '**Source checklist:**', ''])
            if not bound:
                flags['F4'].append(f'{name} (`{path}`): {label}.')
            sources = metadata['sources']
            lines.extend(f'- [ ] {plain(source)}' for source in sources)
            if not sources:
                lines.append('No frontmatter sources.')
            lines.extend(['', '**Citation sentences:**', ''])
            cited = set()
            refs = sorted(other for other in tracked
                          if re.fullmatch(re.escape(path.rsplit('/', 1)[0]) + r'/references/[^/]+\.md', other))
            documents = [(path, body, offset + 1)] + [(ref, local_file(root, ref).read_text(encoding='utf-8'), 0)
                                                  for ref in refs]
            for file, text, base in documents:
                for line, sentence in sentences(text, base):
                    names = families(sentence)
                    if names:
                        cited.update(names)
                        lines.append(excerpt(file, line, sentence))
                        rows.append(('skill', name, file, line, '; '.join(sorted(names)), sentence))
            if not cited:
                lines.append('No matching citations.')
            lines.append('')
            declared = set().union(*(families(source) for source in sources))
            for family in sorted(cited - declared):
                flags['F1'].append(f'{name} (`{path}`): {family} is cited but not in `sources`.')
            for source in sources:
                names = families(source)
                if names and not (names & cited):
                    flags['F2'].append(f'{name} (`{path}`): {plain(source)} has no body or reference citation.')
    return lines, skills


DATED_FAMILIES = {*GUIDANCE, 'MDCG', 'IMDRF', 'MHRA GxP Data Integrity'}
MONTHS = ('january', 'february', 'march', 'april', 'may', 'june', 'july',
          'august', 'september', 'october', 'november', 'december')
MONTH = '|'.join(month + '|' + month[:3] for month in MONTHS)
DATED_EDITION = re.compile(
    r'^\s*[:(,]?\s*(?:(?:final|draft),?\s*)?'
    r'(?:(\d{4}-\d{2}-\d{2})|(?:(\d{1,2})\s+)?(' + MONTH + r')\s+(\d{4})|(\d{4}))\b', re.I)
REVISION_EDITION = re.compile(r'^\s*[:(]?\s*(rev(?:ision)?\.?|(?:v(?:ersion)?|ed(?:ition)?)[. ]?)\s*(\d+(?:\.\d+)*)\b', re.I)


def named_edition(text):
    revision = REVISION_EDITION.match(text)
    if revision:
        return revision[1].lower().rstrip('. ')[:1] + revision[2]
    dated = DATED_EDITION.match(text)
    if not dated:
        return None
    iso, day, month, year, year_only = dated.groups()
    if month:
        number = next(i for i, name in enumerate(MONTHS, 1) if name.startswith(month.lower()))
        return f'{year}-{number:02d}' + (f'-{int(day):02d}' if day else '')
    return iso or year_only


def editions(root, tracked, items):
    observed = defaultdict(set)

    def collect(text, explicit=None):
        for family, pattern in PATTERNS.items():
            for match in pattern.finditer(text):
                tail = text[match.end():]
                key = family
                if family in ('MDCG', 'IMDRF'):
                    number = re.search(r'(?:N\d+|\d{4}-\d+)$', match[0], re.I)
                    if not number:
                        continue
                    key += ' ' + number[0].upper()
                if family in STANDARD:
                    colon = re.match(r'\s*:\s*(' + STANDARD_EDITION + r')\b', tail)
                    if colon:
                        observed[(key, False)].add(re.sub(r'\s+', '', colon[1]))
                    if explicit is not None and re.fullmatch(STANDARD_EDITION, explicit):
                        observed[(key, False)].add(re.sub(r'\s+', '', explicit))
                    continue
                # Outside standard colon syntax, treat publication dates and
                # numbered revisions as distinct ways to identify an edition.
                for value in (tail, explicit or ''):
                    if value == explicit or family in DATED_FAMILIES or REVISION_EDITION.match(value):
                        edition = named_edition(value)
                        if edition:
                            observed[(key, edition[0].isdigit())].add(edition)

    for path in sorted(tracked):
        if not path.startswith(('skills/', 'spec/')):
            continue
        try:
            text = local_file(root, path).read_text(encoding='utf-8')
        except UnicodeDecodeError:
            continue
        if path.endswith('.md'):
            if path.endswith('/SKILL.md'):
                front, text, _ = split_frontmatter(text)
                for source in parse(front)['metadata']['sources']:
                    collect(source)
            for _, sentence in sentences(text):
                collect(sentence)
        else:
            collect(text)
    for item in items:
        collect(item['scope'])
        for source in item['sources']:
            collect(source['title'], source['edition'])
            collect(source['locator'])
    conflicting = defaultdict(set)
    for (name, dated), values in sorted(observed.items()):
        if dated:
            values = {v for v in values if not any(w.startswith(v + '-') for w in values)}
        if len(values) > 1:
            conflicting[name].update(values)
    return [f'{name}: {", ".join(sorted(values))}.' for name, values in sorted(conflicting.items())]


INSTRUCTIONS = [
    '## Part 4: How to record decisions', '',
    'In `worksheet.json`, enter reviewer `name`, `role` and `competence_evidence`. Keep the revision, '
    'entry IDs and bindings, and skill names, paths and hashes as supplied.', '',
    'For each entry or skill, use `accept`, `change`, `withhold` or `not-reviewed` in `decision`, '
    'or leave it `null`. For each decided entry, record a `conclusion`, a public HTTPS `evidence` '
    'reference and `reviewed_on` (YYYY-MM-DD). Record skill notes in `comments`.', '',
    'Preview the declarations with:', '', '```sh',
    'python3 tools/rds_review_pack.py apply --root . --worksheet /path/to/worksheet.json', '```', '',
    'Add `--write` to update the register. `change` and `withhold` record completed negative '
    'reviews, not acceptance. Skill decisions are for the maintainer only and do not change skill files.', '',
]


def build(root, out):
    revision, tracked = tracked_revision(root)
    if REGISTER not in tracked:
        raise ValueError('The revision has no tracked regulatory review register.')
    items = json.loads(local_file(root, REGISTER).read_text(encoding='utf-8'))['items']
    flags = {f'F{i}': [] for i in range(1, 6)}
    rows = []
    part1, membership = register_part(root, tracked, items, rows, flags)
    part2, skills = skill_part(root, tracked, membership, rows, flags)
    flags['F5'] = editions(root, tracked, items)
    counts = ', '.join(f'{code}: {len(messages)}' for code, messages in flags.items())
    total = sum(map(len, flags.values()))
    header = ['# Regulatory review pack', '', f'Repository revision: `{revision}`', '',
              f'Build date (UTC): {datetime.now(timezone.utc).date().isoformat()}', '',
              f'Counts: {len(items)} register entries, {len(skills)} skills, {len(rows)} citations, {total} flags ({counts}).', '',
              'Read each statement against the cited source and record a decision. The pack and the tool '
              'authenticate nothing. A completed review records what one named person concluded about this revision only.', '']
    part3 = ['## Part 3: Flags', '', 'These are flags for the reviewer to judge, not findings of non-compliance.', '']
    part3.extend(f'- {code} {message}' for code, messages in flags.items() for message in messages)
    if not total:
        part3.append('No flags.')
    entries = [dict(id=item['id'], bindings=item['bindings'], decision=None, conclusion=None,
                    evidence=None, reviewed_on=None) for item in items]
    worksheet = dict(format=FORMAT, revision=revision,
                     reviewer=dict(name=None, role=None, competence_evidence=None), entries=entries, skills=skills)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'review-pack.md').write_text('\n'.join(header + part1 + part2 + part3 + [''] + INSTRUCTIONS), encoding='utf-8')
    (out / 'worksheet.json').write_text(json.dumps(worksheet, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    with (out / 'citations.csv').open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(FIELDS)
        writer.writerows(rows)


PREFIXES = {'accept': 'Accepted:', 'change': 'Changes required:', 'withhold': 'Withheld:'}


def decision_of(row, label):
    if not isinstance(row, dict) or 'decision' not in row:
        raise ValueError(f'{label}: expected a decision field.')
    decision = row['decision']
    if decision not in (None, 'not-reviewed', *PREFIXES):
        raise ValueError(f'{label}: unknown decision {decision!r}.')
    return decision


def completed_review(row, reviewer, revision, ident, decision):
    for key in ('name', 'role'):
        if not isinstance(reviewer.get(key), str) or not reviewer[key].strip():
            raise ValueError(f'{ident}: reviewer {key} is required.')
    conclusion = row.get('conclusion')
    if not isinstance(conclusion, str) or not conclusion.strip():
        raise ValueError(f'{ident}: conclusion is required.')
    reviewed_on = row.get('reviewed_on')
    try:
        if not isinstance(reviewed_on, str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', reviewed_on):
            raise ValueError
        date.fromisoformat(reviewed_on)
    except ValueError:
        raise ValueError(f'{ident}: reviewed_on must be a date in YYYY-MM-DD format.') from None
    evidence = row.get('evidence')
    try:
        public = _public_ref(evidence)
    except ValueError:
        public = False
    if not public:
        raise ValueError(f'{ident}: evidence must be a public HTTPS reference.')
    return dict(status='completed', kind='human', by=f"{reviewer['name'].strip()} ({reviewer['role'].strip()})",
                on=reviewed_on, revision=revision, conclusion=f'{PREFIXES[decision]} {conclusion.strip()}',
                evidence=evidence)


def replace_bytes(path, data, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            temporary.chmod(mode)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def validate_written_register(root, path, original, updated):
    mode = stat.S_IMODE(path.stat().st_mode)
    changed = updated != original
    if changed:
        replace_bytes(path, updated, mode)
    valid = False
    try:
        issues = validate_bundle(root)
        if issues:
            details = '; '.join(f"{issue['code']} ({issue['path']}): {issue['message']}" for issue in issues)
            raise ValueError('Assurance validation failed: ' + details)
        valid = True
    finally:
        if changed and not valid:
            replace_bytes(path, original, mode)


def apply(root, worksheet_path, write):
    worksheet = json.loads(worksheet_path.read_text(encoding='utf-8'))
    if not isinstance(worksheet, dict) or worksheet.get('format') != FORMAT:
        raise ValueError(f'Expected a {FORMAT} worksheet.')
    revision = worksheet.get('revision')
    if not isinstance(revision, str) or not re.fullmatch(r'[0-9a-f]{40}', revision):
        raise ValueError('Worksheet revision must be a full 40-hex git SHA.')
    reviewer, entries, skills = (worksheet.get(key) for key in ('reviewer', 'entries', 'skills'))
    if not isinstance(reviewer, dict) or not isinstance(entries, list) or not isinstance(skills, list):
        raise ValueError('Expected a reviewer object and lists of entry and skill rows.')
    path = local_file(root, REGISTER)
    original = path.read_bytes()
    register = json.loads(original)
    by_id = {item['id']: item for item in register['items']}
    reviews, seen = [], set()
    for row in entries:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str):
            raise ValueError('Expected a worksheet entry with a register ID.')
        ident = row['id']
        if ident not in by_id or ident in seen:
            raise ValueError(f'Unknown or repeated register entry: {ident}.')
        seen.add(ident)
        item = by_id[ident]
        if row.get('bindings') != item['bindings']:
            raise ValueError(f'{ident}: worksheet bindings differ from the current register.')
        for binding in item['bindings']:
            name = binding['path']
            try:
                current = digest(root, name) == binding['sha256']
            except OSError:
                current = False
            if not current:
                raise ValueError(f'{ident}: bound file {name} no longer matches its recorded SHA-256.')
        decision = decision_of(row, ident)
        if decision in PREFIXES:
            review = completed_review(row, reviewer, revision, ident, decision)
            item['review'] = review
            reviews.append(dict(id=ident, review=review))
    for index, row in enumerate(skills, 1):
        decision_of(row, f'Skill row {index}')
    if write:
        updated = (json.dumps(register, indent=2, ensure_ascii=False) + '\n').encode('utf-8') if reviews else original
        validate_written_register(root, path, original, updated)
    print(json.dumps(dict(reviews=reviews, skills=skills), indent=2, ensure_ascii=False))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare = commands.add_parser('build')
    prepare.add_argument('--root', type=Path, required=True)
    prepare.add_argument('--out', type=Path, required=True)
    record = commands.add_parser('apply')
    record.add_argument('--root', type=Path, required=True)
    record.add_argument('--worksheet', type=Path, required=True)
    record.add_argument('--write', action='store_true')
    args = parser.parse_args(argv)
    try:
        if args.command == 'build':
            build(args.root.resolve(), args.out)
        else:
            apply(args.root.resolve(), args.worksheet, args.write)
    except (OSError, ValueError, TypeError, KeyError, YamlError) as exc:
        print(f'Review pack: {exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
