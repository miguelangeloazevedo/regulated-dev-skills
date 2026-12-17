#!/usr/bin/env python3
"""Analyse structural change impact from a local graph and proposed change set."""
import argparse
from collections import defaultdict
from fnmatch import fnmatchcase
import json
from pathlib import Path
import re
import subprocess
import sys
import tokenize
import xml.etree.ElementTree as ET

import rds_change as change
import rds_graph as graphs
from rds_hosts import HostError, VERSION, canonical, digest, load_mapping
import rds_testscan as scanner
import validate

SECTIONS = ('direct', 'suspect', 'indirect', 'reverify', 'risk', 'soup', 'stale_approvals',
            'released', 'untraced', 'product_data', 'regulatory_questions', 'unassessable')
CEILING = ('Structural only. This does not establish execution or authenticated identity. '
           'This is a draft analysis for human review, not an approval or regulatory decision.')
MANIFESTS = ('requirements*.txt', 'pyproject.toml', 'poetry.lock', 'package.json', 'package-lock.json',
             'pnpm-lock.yaml', 'yarn.lock', 'go.mod', 'go.sum', 'Cargo.toml', 'Cargo.lock', 'pom.xml',
             'build.gradle*', '*.csproj', 'packages.lock.json', 'Gemfile.lock', 'composer.lock')
QUESTIONS = {
    'all': [('IEC 62304 6.2.3, 6.2.4, 6.3.1', 'What is affected in released or interfacing software?'),
            ('ISO 13485 7.3.9', 'What review, verification and validation are needed?')],
    'eu_certified': [('MDR Annex IX 2.4/4.10', 'What changes need notification or review?')],
    'eu_self_certified': [('ISO 13485 7.3.9', 'Does the declared route still apply?')],
    'eu_legacy': [('MDCG 2020-3 Rev.1 chart C ' + q, 'How does the proposed change answer ' + q + '?')
                  for q in ('C1', 'C2', 'C3', 'C4', 'C5')],
    'us_510k': [('FDA 2017 software change guidance ' + q, 'How does the proposed change answer ' + q + '?')
                for q in ('Q1', 'Q2', 'Q3a', 'Q3b', 'Q4')],
    'us_pma': [('21 CFR 814.39', 'What supplement or reporting requirements apply?')],
    'us_de_novo': [('ISO 13485 7.3.9', 'Does the change affect the basis of the De Novo route?')],
    'us_exempt': [('ISO 13485 7.3.9', 'Does the recorded exemption still apply?')],
    'pccp': [('FD&C 515C PCCP', 'Is the change within the authorised plan and protocol?')],
    'ai_act_high_risk': [('AI Act Art 43(4)', 'Does the change require a new conformity assessment?')],
}
ROUTE_ALIASES = {'us_510(k)': 'us_510k', '510(k)': 'us_510k', 'pma': 'us_pma',
                 'de_novo': 'us_de_novo', 'exempt': 'us_exempt', 'eu_legacy_under_mdr_art_120': 'eu_legacy',
                 'eu_self-certified': 'eu_self_certified', 'ai_act_high-risk': 'ai_act_high_risk'}
CSV_COLUMNS = ('id', 'type', 'title', 'ring', 'distance', 'via', 'reverify', 'approval_state', 'in_cr_scope')


def gap(code, obj, message):
    return dict(severity='warning', code=code, object=obj, message=message)


def strings(value):
    if isinstance(value, str):
        return [value] if value else []
    return [item for item in value if isinstance(item, str) and item] if isinstance(value, list) else []


def code_mapping(path):
    if path and path.suffix.lower() in ('.yaml', '.yml'):
        # The shared YAML subset only accepts identifier keys. Translate the
        # top-level glob keys, retaining its checked list-of-scalars grammar.
        keys, lines = [], []
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            if line and not line[0].isspace() and not line.startswith('#'):
                match = re.fullmatch(r'("(?:[^"\\]|\\.)*"|[^:]+):([ \t].*|)', line)
                if not match:
                    raise HostError('RDS820', 'Expected a YAML glob followed by a list of ids.')
                raw, rest = match.groups()
                key = json.loads(raw) if raw.startswith('"') else raw.strip()
                if key in keys:
                    raise HostError('RDS820', 'Duplicate glob in the code map.')
                line = f'glob{len(keys)}:{rest}'
                keys.append(key)
            lines.append(line)
        checked = validate.parse('\n'.join(lines))
        value = {key: checked[f'glob{i}'] for i, key in enumerate(keys)}
    else:
        value = load_mapping(path) if path else {}
    if not isinstance(value, dict) or any(not isinstance(key, str) or not key or not isinstance(ids, list)
                                          or not ids or strings(ids) != ids for key, ids in value.items()):
        raise HostError('RDS820', 'Expected a code map of non-empty globs to lists of ids.')
    return value


def record_parts(text, path):
    fields, body, _ = validate.split_frontmatter(text)
    fm = validate.parse(fields)
    if (not isinstance(fm, dict) or fm.get('id') != Path(path).stem
            or not isinstance(fm.get('type'), str) or not re.fullmatch(
                re.escape(validate.TYPES.get(fm['type'], '')) + r'-\d+', fm['id'])):
        raise ValueError('invalid record identity')
    parts = re.split(r'^##[ \t]+(.+?)[ \t]*$', body, flags=re.M)
    sections = defaultdict(list)
    if parts[0].strip():
        sections['(before first heading)'].append(parts[0].strip())
    for heading, content in zip(parts[1::2], parts[2::2]):
        sections[heading].append(content.strip())
    return fm, sections


def changed_keys(before, after):
    return sorted(key for key in before.keys() | after.keys()
                  if key not in before or key not in after or before[key] != after[key])


def dependencies(path, text):
    """Extract explicit package names without resolving or installing dependencies."""
    name = Path(path).name
    if not text:
        return set()
    if name in ('package.json', 'package-lock.json', 'packages.lock.json', 'composer.lock'):
        data = json.loads(text)
        if name == 'composer.lock':
            return {row['name'] for key in ('packages', 'packages-dev') for row in data.get(key, [])}
        if name == 'package-lock.json' and 'packages' in data:
            return {key.rsplit('node_modules/', 1)[1] for key in data['packages'] if 'node_modules/' in key}
        if name == 'packages.lock.json':
            return {dep for framework in data['dependencies'].values() for dep in framework}
        return {dep for key in ('dependencies', 'devDependencies', 'peerDependencies', 'optionalDependencies')
                for dep in data.get(key, {})}
    if name == 'pom.xml' or name.endswith('.csproj'):
        root = ET.fromstring(text)
        if name == 'pom.xml':
            names = set()
            for node in root.findall('.//{*}dependency'):
                group, artefact = node.findtext('{*}groupId'), node.findtext('{*}artifactId')
                if not group or not artefact:
                    raise ValueError('incomplete Maven dependency')
                names.add(group.strip() + ':' + artefact.strip())
            return names
        return {node.attrib['Include'] for node in root.findall('.//{*}PackageReference') if 'Include' in node.attrib}
    if name.startswith('requirements'):
        names = set()
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            item = re.match(r'^([A-Za-z0-9][A-Za-z0-9_.-]*)(?=\s*(?:$|[#\[=<>!~;@]))', line)
            if not item:
                raise ValueError('unresolved requirements entry')
            names.add(re.sub(r'[-_.]+', '-', item[1]).lower())
        return names
    if name == 'go.sum':
        return {line.split()[0] for line in text.splitlines() if line.strip()}
    if name == 'go.mod':
        names, block = set(), False
        for line in text.splitlines():
            line = line.split('//', 1)[0].strip()
            if line == 'require (':
                block = True
            elif line == ')':
                block = False
            elif line and (block or line.startswith('require ')):
                names.add(line.removeprefix('require ').split()[0])
        return names
    if name in ('Cargo.lock', 'poetry.lock'):
        return set(re.findall(r'^\[\[package\]\]\s*\nname\s*=\s*["\']([^"\']+)["\']', text, re.M))
    if name in ('pyproject.toml', 'Cargo.toml'):
        return toml_dependencies(name, text)
    if name == 'pnpm-lock.yaml':
        section = re.search(r'^packages:[ \t]*\n((?:[ \t].*\n?|\n)*)', text, re.M)
        if section:
            entries = re.findall(r'^ {2}([^ \t#][^\n]*)$', section[1], re.M)
            names = [re.fullmatch(r'["\']?/?((?:@[^/\s]+/)?[^@/\s]+?)(?:@|/)[^/\s]+["\']?:[ \t]*(?:\{\})?',
                                  entry) for entry in entries]
            if entries and all(names):
                return {item[1] for item in names if item}
        elif re.search(r'^packages: *\{\} *$', text, re.M):
            return set()
    if name == 'yarn.lock':
        headers = [line for line in text.splitlines() if line and not line.startswith(('#', ' ', '\t', '__metadata:'))]
        entries = [re.match(r'^["\']?((?:@[^/\s]+/)?[^@"\'\s,]+)@', line) for line in headers]
        if all(entries) and (entries or '# yarn lockfile v1' in text or '__metadata:' in text):
            return {item[1] for item in entries if item}
    if name == 'Gemfile.lock':
        names = set(re.findall(r'^ {4}([A-Za-z0-9_.-]+) \(', text, re.M))
        if names or re.search(r'^DEPENDENCIES\s*\n(?:\n|\Z)', text, re.M):
            return names
    if name.startswith('build.gradle'):
        return set(re.findall(r'^\s*\w+\s*(?:\(\s*)?["\']([A-Za-z0-9_.-]+:[A-Za-z0-9_.-]+):[^"\'\n]+["\']',
                              text, re.M))
    raise ValueError('dependency names require manual comparison')


def toml_dependencies(name, text):
    # Python 3.9 has no TOML parser. Support flat, declarative dependency
    # entries without running a build; let other layouts fall back to review.
    headers = list(re.finditer(r'^\[([^\[\]\n]+)\][ \t]*(?:#.*)?$', text, re.M))
    if not headers:
        raise ValueError('no recognised TOML tables')
    names = set()
    for i, current in enumerate(headers):
        section = current[1]
        body = text[current.end():headers[i + 1].start() if i + 1 < len(headers) else len(text)]
        if name == 'Cargo.toml':
            kinds = ('dependencies', 'dev-dependencies', 'build-dependencies')
            dependency = next((kind for kind in kinds if kind in section.split('.')), None)
            if dependency:
                suffix = section.split('.' + dependency + '.', 1)[-1] if '.' + dependency + '.' in section else (
                    section[len(dependency) + 1:] if section.startswith(dependency + '.') else '')
                if suffix:
                    names.add(suffix.strip('"\''))
                else:
                    names.update(toml_keys(body))
            elif any(kind in section for kind in kinds):
                raise ValueError('unrecognised Cargo dependency table')
        elif section in ('project', 'project.optional-dependencies', 'dependency-groups', 'build-system'):
            if section == 'project' and re.search(r'^\s*dynamic\s*=\s*\[[^\]]*["\'](?:dependencies|optional-dependencies)["\']', body, re.M):
                raise ValueError('dynamic project dependencies')
            key = {'project': 'dependencies', 'build-system': 'requires'}.get(section, '[A-Za-z0-9_.-]+')
            starts = list(re.finditer(r'^[ \t]*' + key + r'[ \t]*=', body, re.M))
            for entry in starts:
                array = re.match(r'\s*\[(?:\s|#[^\n]*\n|,|"[^"\\\n]*"|\'[^\'\n]*\')*\][ \t]*(?:#.*)?$',
                                 body[entry.end():], re.M)
                if not array:
                    raise ValueError('unrecognised project dependency array')
                for item in re.finditer(r'#[^\n]*|"([^"\n]*)"|\'([^\'\n]*)\'', array[0]):
                    if item[0].startswith('#'):
                        continue
                    package = re.match(r'[A-Za-z0-9][A-Za-z0-9_.-]*', item[1] or item[2] or '')
                    if not package:
                        raise ValueError('unrecognised project dependency name')
                    names.add(re.sub(r'[-_.]+', '-', package[0]).lower())
        elif re.fullmatch(r'tool\.poetry(?:\.group\.[^.]+)?\.(?:dev-)?dependencies', section):
            names.update(re.sub(r'[-_.]+', '-', key).lower() for key in toml_keys(body) if key.lower() != 'python')
    if name == 'pyproject.toml' and not any(header[1] in ('project', 'tool.poetry', 'tool.poetry.dependencies')
                                          for header in headers):
        raise ValueError('unrecognised project dependency tables')
    return names


def toml_keys(body):
    keys = set()
    for line in body.splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        match = re.match(r'^\s*["\']?([A-Za-z0-9_.-]+)["\']?\s*=\s*(.*)', line)
        if not match or not match[2] or match[2].startswith('{') and '}' not in match[2]:
            raise ValueError('unrecognised dependency entry')
        keys.add(match[1])
    return keys


def text_references(content, patterns):
    """Record IDs anywhere in a changed non-test source file, searched as plain text."""
    source = scanner.Source(content)
    return {rid for _line, rid, _kind in scanner._matches(source, [('file', 0, source.text)],
                                                           scanner._patterns(patterns))}


def is_test_file(path):
    # Rust and C/C++ keep tests beside product code and have no test-file naming rule.
    language = scanner._language(Path(path))
    return language not in (None, 'rust', 'c') and scanner._default_file(Path(path), language)


def git_changes(value, records_dir, repo_root, runner, graph, mapping, gaps, read_tests=False):
    git = lambda *args: change._git(list(args), runner, repo_root)
    base, head = (git('rev-parse', '--verify', '--end-of-options', ref + '^{commit}').strip()
                  for ref in change.range_refs(value))
    if not all(change.OID.fullmatch(oid) for oid in (base, head)):
        raise change.ChangeReadError('git did not resolve two commits')
    top = Path(git('rev-parse', '--show-toplevel').rstrip('\n')).resolve()
    prefix = (Path(records_dir).resolve() / 'records').relative_to(top).as_posix() if records_dir else None
    raw = git('diff-tree', '-r', '--name-status', '-z', '--no-renames', '--no-ext-diff', base, head, '--')
    parts = raw.split('\0')[:-1] if raw else []
    if len(parts) % 2 or (raw and not raw.endswith('\0')):
        raise change.ChangeReadError('git returned malformed changed paths')
    direct, untraced, manifests = defaultdict(list), [], []
    ids = sorted(graph.records, key=lambda rid: (-len(rid), rid))
    patterns = ['|'.join(map(re.escape, ids[i:i + 500])) for i in range(0, len(ids), 500)]

    def blob(oid, path):
        obj = oid + ':' + path
        if int(git('cat-file', '-s', obj)) > scanner.MAX_BYTES:
            raise ValueError('file exceeds the analysis size limit')
        return git('cat-file', 'blob', obj)

    for status, path in sorted(zip(parts[::2], parts[1::2]), key=lambda item: item[1]):
        is_record = path.endswith('.md') and (path.startswith(prefix + '/') if prefix else
                                              'records' in Path(path).parts[:-1])
        manifest = any(fnmatchcase(Path(path).name, pattern) for pattern in MANIFESTS)
        mapped = {rid for pattern, targets in mapping.items() if scanner._glob(path, pattern) for rid in targets}
        if not (is_record or manifest or mapped or scanner._language(Path(path))):
            continue
        refs = set(mapped)
        item = dict(path=path, status=status, frontmatter_fields=[], body_sections=[])
        # Test code is read only on request (--scan-tests); otherwise only --code-map can place it.
        unread_test = not (is_record or manifest) and is_test_file(path) and not read_tests
        try:
            if status not in ('A', 'D', 'M', 'T'):
                raise ValueError('unsupported file change')
            if not unread_test:
                _read_change(blob, base, head, path, status, is_record, manifest, mapped, refs, item,
                             manifests, gaps, patterns, read_tests)
        except (ValueError, validate.YamlError, change.ChangeReadError):
            gaps.append(gap('RDS822', path, 'a changed file could not be read as a supported record or source file'))
            if manifest:
                manifests.append((path, set(), set(), False, mapped))
        if not (manifest or is_record) and not refs.intersection(graph.records):
            untraced.append(path)
        for rid in refs:
            direct[rid].append(item)
    return [base, head], direct, untraced, manifests


def _read_change(blob, base, head, path, status, is_record, manifest, mapped, refs, item, manifests, gaps,
                 patterns, read_tests):
    before = blob(base, path) if status != 'A' else ''
    after = blob(head, path) if status != 'D' else ''
    if is_record:
        one, old = record_parts(before, path) if status != 'A' else ({}, {})
        two, new = record_parts(after, path) if status != 'D' else ({}, {})
        refs.update(rid for rid in (one.get('id'), two.get('id')) if rid)
        item.update(frontmatter_fields=changed_keys(one, two), body_sections=changed_keys(old, new))
    elif manifest:
        try:
            old_names, new_names = dependencies(path, before), dependencies(path, after)
            manifests.append((path, new_names - old_names, old_names | new_names, True, mapped))
            if Path(path).name.startswith('build.gradle'):
                gaps.append(gap('RDS822', path, 'only literal Gradle coordinates compared; review the build script'))
        except (ValueError, KeyError, TypeError, AttributeError, ET.ParseError):
            manifests.append((path, set(), set(), False, mapped))
            gaps.append(gap('RDS822', path, 'dependency names could not be compared; review the manifest'))
    elif read_tests and is_test_file(path):
        for content in (before, after):
            try:
                refs.update(hit['id'] for hit in scanner.extract_references(path, content, patterns))
            except (ValueError, SyntaxError, tokenize.TokenError, RecursionError):
                gaps.append(gap('RDS822', path, 'a changed source revision could not be parsed'))
    else:
        for content in (before, after):
            refs.update(text_references(content, patterns))


def impact_rings(graph, direct, depth, gaps):
    suspect, distances = [], {}
    for rid in sorted(direct.keys() & graph.records.keys()):
        for side, edges in [('up', graph.records[rid]['links']), ('down', graph.inverse.get(rid, {}))]:
            for kind, targets in sorted(edges.items()):
                for target in sorted(set(targets)):
                    suspect.append(dict(id=target, direct=rid, direction=side, distance=1, via=kind))
                    if target not in graph.records and kind != 'evidence':
                        gaps.append(gap('RDS821', target, 'suspect link endpoint is not in the supplied graph'))
        for other, distance in graph.both(rid, max_depth=None if depth is None else depth + 1).items():
            distances[other] = min(distance, distances.get(other, distance))
    if depth is not None and any(distance > depth and rid not in direct for rid, distance in distances.items()):
        gaps.append(gap('RDS821', 'graph', f'review walk truncated at depth {depth}'))
    indirect = [dict(id=rid, distance=distances[rid], disposition='review recommended') for rid in sorted(distances)
                if rid not in direct and 1 < distances[rid] and (depth is None or distances[rid] <= depth)]
    return sorted(suspect, key=lambda row: (row['id'], row['direct'], row['direction'], row['via'])), indirect


def verification(graph, near, head, test_dir, gaps, runner, repo_root):
    found = scanner.scan(test_dir, graph) if test_dir else None
    if found:
        gaps.extend(gap('RDS822', row['object'], row['message']) for row in found['gaps'])
    automated = set(found['test_cases_referenced']) if found else set()
    results = []
    for rid, record in sorted(graph.records.items()):
        links = record['links']
        checks = near.intersection(links.get('verifies', []) + links.get('validates', []))
        if record['type'] != 'tc' or not (rid in near or checks):
            continue
        method = 'automated' if rid in automated else record['fields'].get('test_method')
        if method not in ('manual', 'automated'):
            method = 'not identified by scan' if found else 'not assessed'
        rows = []
        for result in graph.inverse.get(rid, {}).get('result_of', []):
            revision = graph.records[result]['fields'].get('revision')
            current = None if head is None or not isinstance(revision, str) or not revision else revision == head
            if current is False and re.fullmatch(r'[0-9a-f]{7,63}', revision) and head.startswith(revision):
                try:
                    current = change._git(['rev-parse', '--verify', '--end-of-options', revision + '^{commit}'],
                                          runner, repo_root).strip() == head
                except change.ChangeReadError:
                    current = None
            rows.append(dict(id=result, revision=revision, current=current))
        results.append(dict(id=rid, verifies_or_validates=sorted(checks), method=method, results=rows))
    return results


def risk(graph, affected, project, cls):
    if 'safety_class' not in project and len(cls) == 1:
        project = cls[0]['fields']
    declared = [validate.class_for(project, graph.records[rid]['fields']) for rid in affected]
    if not declared:
        declared = [validate.class_for(project, {})]
    declared = {item if item in ('A', 'B', 'C', 'none') else None for item in declared}
    safety_class = next((item for item in ('C', 'B') if item in declared), None)
    if safety_class is None and None not in declared:
        safety_class = 'A' if 'A' in declared else 'none'
    clauses = {'IEC 62304 7.4.1': 'review'}
    if safety_class in ('B', 'C', None):
        clauses.update((clause, 'class not set' if safety_class is None else 'review')
                       for clause in ('IEC 62304 7.4.2', 'IEC 62304 7.4.3'))
    risk_graph = graphs.RecordGraph([dict(record, links={k: v for k, v in record['links'].items()
                                                        if k in ('implements', 'mitigates')})
                                     for record in graph.records.values()], graph.source, {})
    candidates = set(affected)
    for rid in sorted(affected):
        candidates.update(risk_graph.both(rid))
    return dict(safety_class=safety_class, clauses=clauses,
                records=sorted(rid for rid in candidates if graph.records[rid]['type'] in ('rc', 'haz')))


def soup_changes(graph, manifests):
    soup = {rid: rec['fields'] for rid, rec in graph.records.items() if rec['type'] == 'soup'}
    rows = []
    for path, new, candidates, compared, mapped in manifests:
        matched = {rid for rid, fields in soup.items() if path in strings(fields.get('manifest')) or rid in mapped}
        identify = {rid: set(strings(fields.get('package'))) for rid, fields in soup.items()}
        if Path(path).name == 'pyproject.toml' or Path(path).name.startswith('requirements'):
            identify = {rid: {re.sub(r'[-_.]+', '-', name).lower() for name in names}
                        for rid, names in identify.items()}
        matched.update(rid for rid, names in identify.items() if names & candidates)
        names = set().union(*identify.values()) if identify else set()
        rows.append(dict(manifest=path, records=sorted(matched), unmatched_dependencies=sorted(new - names),
                         dependency_names_compared=compared, clause='IEC 62304 7.1.3'))
    return rows


def releases(graph, affected):
    baselines, rows = {}, []
    for rid, record in sorted(graph.records.items()):
        if record['type'] == 'bl':
            baselines[rid] = affected.intersection(strings(record['fields'].get('records')))
            if baselines[rid]:
                rows.append(dict(id=rid, type='bl', affected=sorted(baselines[rid])))
    for rid, record in sorted(graph.records.items()):
        if record['type'] == 'rel':
            members = affected.intersection(strings(record['fields'].get('records')))
            for baseline in record['links'].get('releases', []):
                members.update(baselines.get(baseline, set()))
            if members:
                rows.append(dict(id=rid, type='rel', affected=sorted(members)))
    return sorted(rows, key=lambda row: row['id'])


def questions(cls):
    routes = {re.sub(r'[\s]+', '_', token.lower().strip()) for record in cls
              for key in ('regulatory_route', 'regulatory_routes', 'route') for token in strings(record['fields'].get(key))}
    routes = {ROUTE_ALIASES.get(route, route) for route in routes}
    if not routes or routes - (QUESTIONS.keys() - {'all'}):
        routes = QUESTIONS.keys() - {'all'}
    return [dict(route=route, clause=clause, question=question, answer='', disposition='decision by a person')
            for route in ['all', *sorted(routes)] for clause, question in QUESTIONS[route]]


def analyse(args, *, runner=subprocess.run):
    if not (args.range or args.records or args.cr) or args.depth is not None and args.depth < 1:
        raise HostError('RDS820', 'Supply a change set and a depth of at least one, if specified.')
    if args.snapshot and (args.roles or args.project):
        raise HostError('RDS820', '--roles and --project require a records directory.')
    project = {}
    if args.snapshot:
        graph = graphs.load_snapshot(args.snapshot)
    else:
        if not (Path(args.records_dir) / 'records').is_dir():
            raise HostError('RDS820', 'The artefacts directory must contain records/.')
        graph = graphs.load_records_dir(args.records_dir, args.roles, args.project)
        if args.project:
            project = validate.load_project_block(args.project) or {}
            if not isinstance(project, dict):
                project = {}
    gaps = [gap('RDS821', 'snapshot', 'Incomplete snapshot; results apply only to supplied records.')] if not graph.complete else []
    gaps.extend(gap('RDS821', 'snapshot', f"{item['code']} {item['detail']}") for item in graph.gaps)
    gaps.extend(gap('RDS821', item['object'], f"{item['code']} {item['message']}") for item in graph.diagnostics
                if item['severity'] == 'error')
    mapping = code_mapping(args.code_map)
    tips, direct, untraced, manifests = (git_changes(args.range, args.records_dir, args.repo_root, runner,
                                                     graph, mapping, gaps, read_tests=bool(args.scan_tests))
                                         if args.range else
                                         ([], defaultdict(list), [], []))
    soup = soup_changes(graph, manifests)
    for row in soup:
        if row['manifest']:
            for rid in row['records']:
                items = direct[rid]
                if not any(item['path'] == row['manifest'] for item in items):
                    items.append(dict(path=row['manifest'], status='manifest changed', frontmatter_fields=[], body_sections=[]))
    changed = set(direct) | set(args.records)
    cr_record = graph.records.get(args.cr, {})
    scope = set(cr_record.get('links', {}).get('affects', [])) if cr_record.get('type') == 'cr' else set()
    approval = None
    if args.cr:
        check = change.check_cr(graph, explicit=[args.cr], require='approved')
        approval = check['crs'].get(args.cr, {}).get('meets_requirement') if check['complete'] else None
        if cr_record.get('type') != 'cr':
            gaps.append(gap('RDS821', args.cr, 'change request is not in the supplied graph'))
    for rid in changed | scope:
        direct.setdefault(rid, [])
        if rid not in graph.records:
            gaps.append(gap('RDS821', rid, 'direct record is not in the supplied graph'))
    suspect, indirect = impact_rings(graph, direct, args.depth, gaps)
    near = (direct.keys() | {row['id'] for row in suspect}) & graph.records.keys()
    affected = near | {row['id'] for row in indirect}
    cls = [record for record in graph.records.values() if record['type'] == 'cls']
    configured_cls = project.get('intake')
    if isinstance(configured_cls, str):
        selected = [record for record in cls if record['id'] == Path(configured_cls).stem]
        if selected:
            cls = selected
    direct_rows = [dict(id=rid, requested=rid in args.records, from_cr=rid in scope, files=items,
                        frontmatter_fields=sorted({key for item in items for key in item['frontmatter_fields']}),
                        body_sections=sorted({key for item in items for key in item['body_sections']}))
                   for rid, items in sorted(direct.items())]
    reverify = verification(graph, near, tips[-1] if tips else None, args.scan_tests, gaps, runner, args.repo_root)
    metadata = graph.source.get('metadata', {})
    product_data = [dict(id=rid, references=refs) for rid in sorted(affected)
                    if (refs := sorted((ref for ref in graph.records[rid]['external_refs']
                                        if ref['kind'] == 'product_data'), key=canonical))]
    for rid in sorted((changed | scope) & {rid for rid, record in graph.records.items() if record['type'] == 'soup'}):
        if not any(rid in row['records'] for row in soup):
            soup.append(dict(manifest=None, records=[rid], unmatched_dependencies=[], dependency_names_compared=False,
                             clause='IEC 62304 7.1.3'))
    result = dict(direct=direct_rows, suspect=suspect, indirect=indirect, reverify=reverify,
                  risk=risk(graph, affected, project, cls), soup=soup,
                  stale_approvals=dict(records=sorted(rid for rid in direct if graph.records.get(rid, {}).get('status') == 'approved'),
                                       cr=args.cr, recorded_cr_approval=approval, affects=sorted(scope),
                                       out_of_scope=sorted(changed - scope) if approval is True else None),
                  released=releases(graph, affected), untraced=untraced,
                  product_data=product_data if metadata.get('preset') == 'design-control' else [],
                  regulatory_questions=questions(cls), unassessable=sorted({canonical(item): item for item in gaps}.values(),
                                                                           key=lambda row: (row['object'], row['message'])))
    records = {rid: {key: value for key, value in rec.items() if key != 'source'}
               for rid, rec in sorted(graph.records.items())}
    result.update(change_set=dict(records=sorted(set(args.records)), cr=args.cr, range=tips, depth=args.depth),
                  graph_source_digest=digest(dict(kind=graph.source['kind'], records=records, project=project,
                                                  metadata={k: v for k, v in metadata.items() if k != 'read_at'},
                                                  complete=graph.complete, gaps=graph.gaps)),
                  tool_version=VERSION, complete=not result['unassessable'], limitations=CEILING)
    result['change_id'] = args.cr or 'impact-' + digest(result['change_set'])[:12]
    involved = affected | {row['id'] for row in cls} | scope | {args.cr}
    involved.update(row['id'] for row in reverify + result['released'])
    involved.update(test_result['id'] for row in reverify for test_result in row['results'])
    involved.update(rid for row in result['soup'] for rid in row['records'])
    result['fingerprint'] = digest(dict(change_set=result['change_set'], record_revisions={
        rid: graph.records[rid]['revision'] for rid in sorted(involved & graph.records.keys())},
        graph_source_digest=result['graph_source_digest'], tool_version=VERSION, note_body=render_note(result)))
    return result, graph


def _md(value):
    """Markdown text that renders as the literal value: no emphasis, links, HTML, entities or line breaks."""
    # Backslash escapes stay readable where a host shows the note as plain text.
    text = ' '.join(str(value).replace('\r\n', '\n').replace('\r', '\n').split('\n'))
    return re.sub(r'([\\`*_{}\[\]<>|~&])', r'\\\1', text)


def _code(value):
    """A code span shows its content literally; values containing a backtick fall back to escaped text."""
    text = ' '.join(str(value).replace('\r\n', '\n').replace('\r', '\n').split('\n'))
    return _md(text) if '`' in text or not text.strip() else '`' + text + '`'


TITLES = {'direct': 'Changed records', 'suspect': 'Suspect links (distance 1)',
          'indirect': 'Reachable beyond distance 1 (review recommended)', 'reverify': 'Verification to repeat',
          'risk': 'Risk activities', 'soup': 'SOUP', 'stale_approvals': 'Approvals and change request scope',
          'released': 'Released software affected', 'untraced': 'Changed files with no record',
          'product_data': 'Product data', 'regulatory_questions': 'Regulatory questions (decision by a person)',
          'unassessable': 'Not assessable'}
HEADINGS = {'id': 'Record', 'cr': 'CR', 'from_cr': 'From CR', 'url': 'URL'}


def _cell(value):
    if value is None:
        return 'not known'
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    if isinstance(value, dict):
        # Nested host data is rendered in key order so equivalent JSON gives the same note.
        return '; '.join(f'{str(key).replace("_", " ")}: {_cell(value[key])}' for key in sorted(value, key=str))
    if isinstance(value, (list, tuple)):
        return ', '.join(_cell(item) for item in value) if value else 'none'
    return str(value)


def _words(key):
    words = [{'cr': 'CR', 'id': 'ID', 'url': 'URL', 'soup': 'SOUP'}.get(word, word) for word in key.split('_')]
    return ' '.join([words[0][:1].upper() + words[0][1:]] + words[1:])


def _heading(key):
    return HEADINGS.get(key, _words(key))


def note_sections(report):
    """Yield (key, rows) per section; rows are the items a reviewer would count."""
    for key in SECTIONS:
        section = report[key]
        if isinstance(section, dict):
            section = list(section.get('records') or [])
        yield key, section


def note_tables(report):
    """Yield (key, title, columns, rows of cell strings) per section, in section order."""
    for key in SECTIONS:
        section = report[key]
        if isinstance(section, dict):
            columns = ['Item', 'Value']
            rows = [[_words(key_name), _cell(value)] for key_name, value in section.items()]
        else:
            columns = []
            for row in section:
                for name in (row if isinstance(row, dict) else {'item': row}):
                    if name not in columns:
                        columns.append(name)
            rows = [[_cell((row if isinstance(row, dict) else {'item': row}).get(name, '')) for name in columns]
                    for row in section]
            columns = [_heading(name) for name in columns]
        yield key, TITLES[key], columns, rows


def note_header(report, previous):
    cr = report['change_set']['cr'] or 'not supplied'
    tips = '..'.join(report['change_set']['range']) or 'not supplied'
    result = [('Change', report['change_id']), ('CR', cr), ('Range', tips),
              ('Analysis coverage', 'No input gaps found' if report['complete'] else 'Partial'),
              ('Graph source digest', report['graph_source_digest'])]
    if 'fingerprint' in report:
        result.append(('Fingerprint', report['fingerprint']))
    if previous:
        result.append(('Previous fingerprint', previous))
    return result


def render_note(report, previous=None):
    lines = ['# Change impact analysis', '']
    lines.extend(f'- {label}: {_code(value)}' for label, value in note_header(report, previous))
    lines.extend(['', '| Section | Items |', '| --- | --- |'])
    lines.extend(f'| {TITLES[key]} | {len(rows)} |' for key, rows in note_sections(report))
    lines.append('')
    for number, (_key, title, columns, rows) in enumerate(note_tables(report), 1):
        lines.extend([f'## {number}. {title}', ''])
        if rows:
            lines.append('| ' + ' | '.join(_md(column) for column in columns) + ' |')
            lines.append('|' + ' --- |' * len(columns))
            lines.extend('| ' + ' | '.join(_md(cell) for cell in row) + ' |' for row in rows)
        else:
            lines.append('None listed.')
        lines.append('')
    lines.extend(['## Suspect dispositions', '', '| Item | No impact + reason | Updated + reference | Pending |',
                  '| --- | --- | --- | --- |'])
    lines.extend(f'| {_md(rid)} | | | |' for rid in sorted({row['id'] for row in report['suspect']}))
    return '\n'.join([*lines, '', CEILING, ''])


def write_csv(report, graph, path, excel=False):
    entries = defaultdict(list)
    for row in report['suspect']:
        entries[row['id']].append(row)
    direct = {row['id'] for row in report['direct']}
    indirect = {row['id']: row['distance'] for row in report['indirect']}
    reverify = {row['id'] for row in report['reverify']}
    scope = report['stale_approvals']['affects']
    rows = []
    for rid in sorted(direct | entries.keys() | indirect.keys()):
        record = graph.records.get(rid, {})
        links = entries[rid]
        ring, distance = (('direct', 0) if rid in direct else ('suspect-' + links[0]['direction'], 1) if links
                          else ('indirect', indirect[rid]))
        rows.append((rid, record.get('type'), record.get('title'), ring, distance,
                     ';'.join(sorted({row['via'] for row in links})), rid in reverify, record.get('status'),
                     rid in scope if report['change_set']['cr'] else None))
    graphs._write_csv(path, CSV_COLUMNS, rows, excel)


def source_arguments(parser):
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--records-dir', type=Path)
    source.add_argument('--snapshot', type=Path)
    parser.add_argument('--roles', type=Path)
    parser.add_argument('--project', type=Path)
    parser.add_argument('--range')
    parser.add_argument('--repo-root', type=Path, default=Path.cwd())
    parser.add_argument('--records', nargs='+', default=[])
    parser.add_argument('--cr')
    parser.add_argument('--code-map', type=Path)
    parser.add_argument('--scan-tests', type=Path)
    parser.add_argument('--depth', type=int)


def main(argv=None, *, runner=subprocess.run, transport=None, gh_runner=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    inspect = commands.add_parser('analyse')
    source_arguments(inspect)
    inspect.add_argument('--json', action='store_true')
    inspect.add_argument('--csv')
    inspect.add_argument('--csv-excel', action='store_true')
    inspect.add_argument('--note', type=Path)
    append = commands.add_parser('write')
    source_arguments(append)
    append.add_argument('--to', default='file:.')
    append.add_argument('--mapping', type=Path)
    append.add_argument('--write', action='store_true')
    append.add_argument('--fingerprint')
    args = parser.parse_args(argv)
    try:
        if args.command == 'write':
            import rds_notes
            report, _ = analyse(args, runner=runner)
            options = {} if gh_runner is None else {'runner': gh_runner}
            mapping = load_mapping(args.mapping) if args.mapping is not None else None
            if args.mapping is not None and not isinstance(mapping, dict):
                raise HostError('RDS827', 'A draft-field mapping must be an object.')
            result = rds_notes.write_note(args.to, report, transport=transport, mapping=mapping,
                                          write=args.write, fingerprint=args.fingerprint, **options)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if (args.csv_excel and not args.csv) or (args.csv == '-' and args.json):
            raise HostError('RDS820', '--csv-excel requires --csv; --csv - cannot be combined with --json.')
        report, graph = analyse(args, runner=runner)
        if args.note:
            try:
                with args.note.open('x', encoding='utf-8', newline='\n') as handle:
                    handle.write(render_note(report))
            except OSError:
                raise HostError('RDS823', 'Cannot create the note; existing notes are never overwritten.') from None
        if args.csv:
            write_csv(report, graph, args.csv, args.csv_excel)
        stream = sys.stderr if args.csv == '-' else sys.stdout
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render_note(report), file=stream)
        return 0 if report['complete'] else 1
    except HostError as error:
        print(f'error {error.code} impact: {error.detail}', file=sys.stderr)
    except graphs.GraphError as error:
        print(f'error {error}', file=sys.stderr)
    except (OSError, ValueError, change.ChangeReadError, validate.YamlError):
        print('error RDS820 impact: cannot read the graph or change set', file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
