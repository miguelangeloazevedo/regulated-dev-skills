#!/usr/bin/env python3
"""Find static record references in test code without loading or running it."""
import argparse
import ast
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
import fnmatch
import heapq
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tokenize

import rds_graph
from validate import PREFIX_TO_TYPE

MAX_BYTES = 1_000_000
MAX_FILES = 20_000
REQUIREMENTS = frozenset({'sys', 'sw', 'spec', 'req', 'rc', 'un'})
DEFAULT_IDS = r'(?:' + '|'.join(sorted(PREFIX_TO_TYPE)) + r')-[0-9]+'
LIMITATIONS = [
    'Static references are not verification or validation evidence and do not change coverage.',
    'The scan does not establish test execution, approval or authenticated identity.',
    'An absent reference does not establish missing verification; tests may be manual or outside the scan.',
]


@dataclass
class Unit:
    name: str
    start: int
    anchor: int
    end: int
    fragments: list = field(default_factory=list)


class Source:
    def __init__(self, text):
        self.text = text.replace('\r\n', '\n').replace('\r', '\n')
        self.starts = [0] + [m.end() for m in re.finditer('\n', self.text)]
        self.lines = [self.text[a:b] for a, b in zip(self.starts, self.starts[1:])]
        if self.starts[-1] < len(self.text):
            self.lines.append(self.text[self.starts[-1]:])

    def line(self, offset):
        return bisect_right(self.starts, offset)

    def offset(self, line, column, utf8=False):
        start = self.starts[line - 1]
        if utf8:
            column = len(self.lines[line - 1].encode('utf-8')[:column].decode('utf-8'))
        return start + column


def _with_comments(source, units, comments):
    """Assign comments to the nearest unit, not also its enclosing suites."""
    units.sort(key=lambda unit: (unit.start, -unit.end))
    comments = sorted(comments)
    offsets = [start for start, _ in comments]
    used = set()
    for unit in units:
        boundary = unit.start
        index = bisect_left(offsets, boundary) - 1
        while index >= 0 and index not in used:
            start, end = comments[index]
            between = source.text[end:boundary]
            prefix = source.text[source.starts[source.line(start) - 1]:start]
            if between.strip() or between.count('\n') != 1 or prefix.strip():
                break
            unit.fragments.append(('comment', start, source.text[start:end]))
            used.add(index)
            boundary = start
            index -= 1
    active = []
    next_unit = 0
    for index, (start, end) in enumerate(comments):
        while next_unit < len(units) and units[next_unit].start <= start:
            heapq.heappush(active, (-units[next_unit].start, units[next_unit].end, next_unit))
            next_unit += 1
        while active and active[0][1] <= start:
            heapq.heappop(active)
        if active and index not in used:
            units[active[0][2]].fragments.append(('comment', start, source.text[start:end]))
    return units


def _python(source):
    tree = ast.parse(source.text)
    comments = [(source.offset(*t.start), source.offset(*t.end))
                for t in tokenize.generate_tokens(io.StringIO(source.text).readline)
                if t.type == tokenize.COMMENT]
    classes = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    bases = {'TestCase', 'unittest.TestCase'}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            bases.update((alias.asname or alias.name) + '.TestCase' for alias in node.names
                         if alias.name == 'unittest')
        if isinstance(node, ast.ImportFrom) and node.module in {'unittest', 'unittest.case'}:
            bases.update(alias.asname or alias.name for alias in node.names if alias.name == 'TestCase')
    pending = list(classes.values())
    while pending:
        known = {node.name for node in pending if any(ast.unparse(base) in bases for base in node.bases)}
        if not known:
            break
        bases.update(known)
        pending = [node for node in pending if node.name not in known]

    def span(node):
        return (source.offset(node.lineno, node.col_offset, utf8=True),
                source.offset(node.end_lineno, node.end_col_offset, utf8=True))

    def walk(body, owner=None):
        for node in body:
            if isinstance(node, ast.ClassDef):
                yield from walk(node.body, node)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if owner is not None and not (owner.name.startswith('Test') or owner.name in bases):
                    continue
                if not node.name.startswith('test'):
                    continue
                anchor, end = span(node)
                start = min((span(d)[0] - 1 for d in node.decorator_list), default=anchor)
                # Include inline and trailing indented comments beyond the last AST statement.
                last = node.end_lineno
                for line in source.lines[last:]:
                    if not line.strip():
                        last += 1
                    elif line.lstrip().startswith('#') and len(line) - len(line.lstrip()) > node.col_offset:
                        last += 1
                    else:
                        break
                end = source.starts[last] if last < len(source.starts) else len(source.text)
                name = node.name if owner is None else owner.name + '.' + node.name
                fragments = [('name', anchor, name)]
                for decorator in node.decorator_list:
                    a, b = span(decorator)
                    fragments.append(('tag', a, source.text[a:b]))
                if ast.get_docstring(node, clean=False) is not None:
                    a, b = span(node.body[0])
                    fragments.append(('doc', a, source.text[a:b]))
                yield Unit(name, start, anchor, end, fragments)
    return _with_comments(source, list(walk(tree.body)), comments)


def _patterns(extra=(), ids=()):
    # Chunk the literals to keep each compiled expression bounded in large snapshots.
    literals = sorted(ids, key=lambda value: (-len(value), value))
    alternatives = ['|'.join(map(re.escape, literals[i:i + 500])) for i in range(0, len(literals), 500)]
    return [re.compile(r'(?<!\w)(?:' + pattern + r')(?!\w)')
            for pattern in [*alternatives, DEFAULT_IDS, *extra]]


def _matches(source, fragments, patterns):
    found = set()
    for kind, offset, text in fragments:
        for pattern in patterns:
            for match in pattern.finditer(text):
                if match.group():
                    found.add((source.line(offset + match.start()), match.group(), kind))
    return sorted(found)


LANGUAGES = {
    '.py': 'python', '.js': 'js', '.jsx': 'js', '.mjs': 'js', '.cjs': 'js',
    '.ts': 'js', '.tsx': 'js', '.mts': 'js', '.cts': 'js', '.java': 'java', '.kt': 'kotlin',
    '.cs': 'csharp', '.go': 'go', '.rs': 'rust', '.c': 'c', '.h': 'c', '.cc': 'c',
    '.cpp': 'c', '.cxx': 'c', '.hh': 'c', '.hpp': 'c', '.hxx': 'c', '.feature': 'gherkin',
}


def _language(path):
    return LANGUAGES.get(path.suffix.lower())


@dataclass
class Token:
    value: str
    start: int
    end: int
    content: tuple = ()


LEXEME = re.compile(r'''\s+|//|/\*|"|\x27|`|\w+(?:\$\w+)*|=>|::|.''')
CHAR = re.compile(r"'(?:[^'\\\n]|\\(?:x[0-9a-fA-F]{2}|u\{[0-9a-fA-F]+\}|.))'")
RUST_RAW = re.compile(r'(?:br|r)(#*)"')
CPP_RAW = re.compile(r'(?:u8|u|U|L)?R"([^\s()\\]{0,16})\(')
JS_REGEX = re.compile(r'/((?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+)/[a-z]*')
BLOCK_MARKERS = re.compile(r'/\*|\*/')


def _literal_end(text, start, delimiter, *, escaped, multiline, doubled=False):
    seek = re.compile(r'\\|\n|' + re.escape(delimiter)) if escaped else re.compile(re.escape(delimiter))
    while True:
        hit = seek.search(text, start)
        if hit is None:
            raise ValueError('unterminated literal')
        mark = hit.group()
        if mark == delimiter:
            if doubled and text.startswith(delimiter, hit.end()):
                start = hit.end() + len(delimiter)
                continue
            return hit.start(), hit.end()
        if mark == '\n' and not multiline:
            raise ValueError('newline in literal')
        start = hit.end() + (mark == '\\')


def _lex(source, language):
    """Tokenise declaration syntax and balance delimiters outside literals/comments."""
    text = source.text
    tokens, comments, pairs, stack = [], [], {}, []
    at = 0
    while at < len(text):
        found = LEXEME.match(text, at)
        if found is None:
            raise ValueError('unrecognised source token')
        value = found.group()
        end = found.end()
        if value.isspace():
            at = end
            continue
        if value == '//':
            next_line = text.find('\n', end)
            end = len(text) if next_line < 0 else next_line
            comments.append((at, end))
            at = end
            continue
        if value == '/*':
            depth = 1
            while depth:
                close = BLOCK_MARKERS.search(text, end)
                if close is None:
                    raise ValueError('unterminated block comment')
                end = close.end()
                if close.group() == '*/':
                    depth -= 1
                elif language in {'rust', 'kotlin'}:
                    depth += 1
            comments.append((at, end))
            at = end
            continue
        raw = (RUST_RAW.match(text, at) if language == 'rust' and value in {'r', 'br'} else
               CPP_RAW.match(text, at) if language == 'c' and value in {'R', 'u8R', 'uR', 'UR', 'LR'} else None)
        content_start = content_end = None
        if raw:
            delimiter = '"' + raw[1] if language == 'rust' else ')' + raw[1] + '"'
            content_start = raw.end()
            content_end, end = _literal_end(text, content_start, delimiter, escaped=False, multiline=True)
        elif language == 'rust' and value == "'":
            char = CHAR.match(text, at)
            if char:
                content_start, content_end, end = at + 1, char.end() - 1, char.end()
        elif value in {'"', "'", '`'} or (language == 'csharp' and text.startswith('@"', at)):
            verbatim = value == '@'
            triple = language in {'java', 'kotlin', 'csharp'} and text.startswith('"""', at)
            delimiter = '"""' if triple else '"' if verbatim else value
            content_start = at + len(delimiter) + verbatim
            escaped = not (verbatim or (triple and language in {'csharp', 'kotlin'})
                           or (value == '`' and language in {'go', 'kotlin'}))
            content_end, end = _literal_end(text, content_start, delimiter, escaped=escaped,
                                            multiline=triple or verbatim or value == '`', doubled=verbatim)
        elif (language == 'js' and value == '/' and
              (not tokens or tokens[-1].value in {'=', '(', '[', ',', ':', 'return', '=>', '!', '&&', '||'})):
            regex = JS_REGEX.match(text, at)
            if regex:
                tokens.append(Token('<regex>', at, regex.end()))
                at = regex.end()
                continue
        if content_start is not None:
            tokens.append(Token('<literal>', at, end, (content_start, content_end)))
        else:
            index = len(tokens)
            if value in {'(', '[', '{'}:
                stack.append((value, index))
            elif value in {')', ']', '}'}:
                need = {')': '(', ']': '[', '}': '{'}[value]
                if not stack or stack[-1][0] != need:
                    raise ValueError('unmatched delimiter')
                _, begin = stack.pop()
                pairs[begin] = index
            tokens.append(Token(value, at, end))
        at = end
    if stack:
        raise ValueError('unterminated group')
    return tokens, pairs, comments


class Declarations:
    def __init__(self, source, language):
        self.source = source
        self.text = source.text
        self.tokens, self.pairs, self.comments = _lex(source, language)

    def value(self, index):
        return self.tokens[index].value if 0 <= index < len(self.tokens) else ''

    def top(self, start, end):
        """Yield the top-level tokens in a group, including nested openers."""
        while start < end:
            yield start
            start = self.pairs.get(start, start) + 1

    def name(self, index):
        token = self.tokens[index]
        if token.content:
            start, end = token.content
            value = self.text[start:end]
        else:
            start, value = token.start, token.value
        return value, ('name', start, value)

    def fragment(self, kind, start, last):
        a, b = self.tokens[start].start, self.tokens[last].end
        return kind, a, self.text[a:b]

    def unit(self, name, start, anchor, last, fragments):
        return Unit(name, self.tokens[start].start, self.tokens[anchor].start, self.tokens[last].end, fragments)

    def body_end(self, after, *, expression=False):
        for index in self.top(after, len(self.tokens)):
            token = self.tokens[index]
            if token.value == '{':
                return self.pairs[index]
            if token.value == ';':
                return index
            if expression and token.value in {'=', '=>'}:
                line_end = self.text.find('\n', token.end)
                last = index
                for item in self.top(index + 1, len(self.tokens)):
                    if (line_end >= 0 and self.tokens[item].start >= line_end) or self.value(item) == '}':
                        break
                    last = self.pairs.get(item, item)
                    if self.value(item) == ';':
                        break
                return last
            if token.value in {')', '}', '@', '#'}:
                break
        raise ValueError('test declaration has no recognised body')


def _javascript(d):
    for i, token in enumerate(d.tokens):
        if token.value not in {'it', 'test', 'describe'} or d.value(i - 1) in {'.', 'function'}:
            continue
        call = i + 1
        while d.value(call) == '.' and d.value(call + 1) in {'only', 'skip', 'todo', 'concurrent', 'each', 'failing'}:
            modifier = d.value(call + 1)
            call += 2
            if modifier == 'each':
                if d.value(call) == '(':
                    call = d.pairs[call] + 1
                elif d.value(call) == '<literal>':
                    call += 1
        if d.value(call) != '(' or d.value(call + 1) == ')':
            continue
        last = d.pairs[call]
        title = call + 1
        fragments = []
        if d.value(title) == '<literal>' and d.value(title + 1) in {',', ')'}:
            name, fragment = d.name(title)
            if not (d.text[d.tokens[title].start] == '`' and '${' in name):
                fragments.append(fragment)
        if not fragments:
            name = token.value + ' (dynamic title)'
        yield d.unit(name, i, i, last, fragments)


def _go(d):
    pending = []
    for i, token in enumerate(d.tokens):
        while pending and i > pending[-1]:
            pending.pop()
        if (token.value == 'func' and re.fullmatch(r'Test(?:[^a-z]\w*)?', d.value(i + 1))
                and d.value(i + 2) == '('):
            anchor = i + 1
            last = d.body_end(d.pairs[i + 2] + 1)
        elif (pending and token.value == 'Run' and d.value(i - 1) == '.' and d.value(i - 2) == 't'
              and d.value(i + 1) == '(' and d.value(i + 2) == '<literal>' and d.value(i + 3) == ','):
            anchor = i + 2
            last = d.pairs[i + 1]
            i -= 2
        else:
            continue
        pending.append(last)
        name, fragment = d.name(anchor)
        yield d.unit(name, i, i, last, [fragment])


def _c(d):
    for i, token in enumerate(d.tokens):
        if (token.value not in {'TEST', 'TEST_F', 'TEST_P', 'TEST_CASE', 'SECTION'} or d.value(i + 1) != '('
                or d.value(d.pairs[i + 1] + 1) != '{'):
            continue
        call_end = d.pairs[i + 1]
        fragments = []
        if token.value in {'TEST', 'TEST_F', 'TEST_P'} and d.value(i + 3) == ',':
            first, a = d.name(i + 2)
            second, b = d.name(i + 4)
            name, fragments = first + '.' + second, [a, b]
        elif d.value(i + 2) == '<literal>':
            name, fragment = d.name(i + 2)
            fragments.append(fragment)
            fragments.extend(d.fragment('tag', j, j) for j in d.top(i + 3, call_end)
                             if d.value(j) == '<literal>')
        else:
            continue
        yield d.unit(name, i, i, d.pairs[call_end + 1], fragments)


TEST_MARKERS = {'java': {'Test', 'ParameterizedTest'}, 'kotlin': {'Test', 'ParameterizedTest'},
                'csharp': {'Fact', 'Theory', 'Test', 'TestMethod'}, 'rust': {'test'}}


def _annotation(d, index, language):
    if language in {'java', 'kotlin'} and d.value(index) == '@':
        name = index + 1
        while d.value(name + 1) == '.':
            name += 2
        last = d.pairs.get(name + 1, name) if d.value(name + 1) == '(' else name
        if not d.value(name):
            raise ValueError('incomplete annotation')
        return {d.value(name)}, last
    if language == 'rust' and d.value(index) == '#' and d.value(index + 1) == '[':
        return {d.value(index + 2)}, d.pairs[index + 1]
    if language == 'csharp' and d.value(index) == '[':
        last = d.pairs[index]
        names = {d.value(j).removesuffix('Attribute') for j in d.top(index + 1, last)
                 if d.value(j + 1) in {'(', ',', ']'}}
        return names, last
    return None


def _annotated(d, language):
    i = 0
    while i < len(d.tokens):
        start = i
        annotations, names = [], set()
        while (item := _annotation(d, i, language)) is not None:
            markers, last = item
            names.update(markers)
            annotations.append(d.fragment('tag', i, last))
            i = last + 1
        if not names & TEST_MARKERS[language]:
            i = max(i, start + 1)
            continue
        for index in d.top(i, len(d.tokens)):
            value = d.value(index)
            if value == '(' and (re.fullmatch(r'\w+', d.value(index - 1)) or d.tokens[index - 1].content):
                anchor = index - 1
                name, fragment = d.name(anchor)
                last = d.body_end(d.pairs[index] + 1, expression=language in {'kotlin', 'csharp'})
                yield d.unit(name, start, anchor, last, [fragment, *annotations])
                break
            if value in {';', '{', '}', '=', '@', '#'}:
                raise ValueError('test annotation not followed by a recognised declaration')
        else:
            raise ValueError('test annotation without a declaration')


GHERKIN_HEADER = re.compile(r'(Feature|Rule|Background|Scenario Outline|Scenario Template|Scenario|Example|Examples|Scenarios):\s*(.*)')
GHERKIN_MARKER = re.compile(r'(Feature|Rule|Background|Scenario(?: Outline| Template)?|Example(?:s)?)[ \t]*$')


def _gherkin(source):
    units, comments, tags, feature_tags, rule_tags = [], [], [], [], []
    feature, active, doc = False, None, None
    for at, line in zip(source.starts, source.lines):
        stripped = line.strip()
        start = at + len(line) - len(line.lstrip())
        if doc is not None:
            if stripped == doc:
                doc = None
            continue
        if stripped.startswith(('"""', '```')):
            doc = stripped[:3]
        elif stripped.startswith('#'):
            comments.append((start, start + len(stripped)))
        elif stripped.startswith('@'):
            if any(not tag.startswith('@') or tag == '@' for tag in stripped.split()):
                raise ValueError('malformed tags')
            tags.append(('tag', start, stripped))
        elif (header := GHERKIN_HEADER.fullmatch(stripped)) is not None:
            kind, title = header.groups()
            lead = tags[0][1] if tags else start
            if kind not in {'Examples', 'Scenarios'} and active is not None:
                active.end = lead
                active = None
            if kind == 'Feature':
                if feature:
                    raise ValueError('multiple features')
                feature, feature_tags = True, tags
            elif not feature:
                raise ValueError('missing feature')
            elif kind == 'Rule':
                rule_tags = tags
            elif kind in {'Scenario Outline', 'Scenario Template', 'Scenario', 'Example'}:
                fragments = [('name', start + header.start(2), title), *feature_tags, *rule_tags, *tags]
                active = Unit(title, lead, start, len(source.text), fragments)
                units.append(active)
            tags = []
        elif GHERKIN_MARKER.fullmatch(stripped) or (stripped and not feature):
            raise ValueError('unrecognised feature structure')
        elif stripped and tags:
            raise ValueError('tags not followed by a declaration')
    if doc is not None or not feature or tags:
        raise ValueError('incomplete feature')
    return _with_comments(source, units, comments)


def _units(language, source):
    if language == 'python':
        return _python(source)
    if language == 'gherkin':
        return _gherkin(source)
    if language is None:
        return []
    d = Declarations(source, language)
    finder = {'js': _javascript, 'go': _go, 'c': _c}.get(language)
    units = list(finder(d) if finder else _annotated(d, language))
    for unit in _with_comments(source, units, d.comments):
        unit.fragments = [('doc' if kind == 'comment' and (
            (language in {'java', 'kotlin'} and text.startswith('/**')) or
            (language in {'csharp', 'rust'} and text.startswith('///')) or
            (language == 'rust' and text.startswith(('/**', '/*!', '//!')))
        ) else kind, start, text) for kind, start, text in unit.fragments]
    return units


def extract_references(path, text, id_patterns=()):
    """Return unique {id, line, context} hits, with a file-level fallback.

    Custom expressions are additive. Recognised test units restrict the search
    to their trace-bearing fragments; other files are searched as plain text.
    Parse errors in recognised source formats propagate to the caller.
    """
    source = Source(text)
    units = _units(_language(Path(path)), source)
    fragments = [fragment for unit in units for fragment in unit.fragments] if units else [('file', 0, text)]
    matches = {(line, rid) for line, rid, _ in _matches(source, fragments, _patterns(id_patterns))}
    return [{'id': rid, 'line': line, 'context': source.lines[line - 1].rstrip('\r\n')}
            for line, rid in sorted(matches)]


def _default_file(path, language):
    name = path.name
    if language == 'python':
        return name.startswith('test_') or name.endswith('_test.py')
    if language == 'js':
        return '.test.' in name or '.spec.' in name or '__tests__' in path.parts[:-1]
    if language in {'java', 'kotlin'}:
        return path.stem.endswith(('Test', 'Tests'))
    if language == 'csharp':
        return path.stem.endswith('Tests')
    if language == 'go':
        return name.endswith('_test.go')
    return language in {'rust', 'c', 'gherkin'}


def _glob(relative, pattern):
    parts = relative.split('/')
    if '/' not in pattern:
        return any(fnmatch.fnmatchcase(part, pattern) for part in parts)

    def match(path, glob):
        if not glob:
            return not path
        if glob[0] == '**':
            return any(match(path[i:], glob[1:]) for i in range(len(path) + 1))
        return bool(path and fnmatch.fnmatchcase(path[0], glob[0]) and match(path[1:], glob[1:]))
    return match(parts, pattern.split('/'))


def _diagnostic(code, obj, message, severity='warning'):
    return {'code': code, 'object': obj, 'message': message, 'severity': severity}


def _files(root, include, exclude, gaps):
    def failed(error):
        relative = os.path.relpath(error.filename or root, root)
        gaps.append(_diagnostic('RDS601', relative, 'cannot traverse source directory'))

    if not root.is_dir() or root.is_symlink():
        gaps.append(_diagnostic('RDS601', '.', 'scan root is not a readable, non-symlink directory'))
        return
    for directory, dirs, files in os.walk(root, onerror=failed):
        parent = Path(directory)
        kept = []
        for name in sorted(dirs):
            path = parent / name
            relative = path.relative_to(root).as_posix()
            if name == '.git' or any(_glob(relative, glob) for glob in exclude):
                continue
            if path.is_symlink():
                gaps.append(_diagnostic('RDS601', relative, 'symlink directory not scanned'))
            else:
                kept.append(name)
        dirs[:] = kept
        for name in sorted(files):
            path = parent / name
            relative = path.relative_to(root).as_posix()
            language = _language(path)
            selected = (any(_glob(relative, glob) for glob in include) if include
                        else _default_file(path.relative_to(root), language))
            if selected and not any(_glob(relative, glob) for glob in exclude):
                yield path, relative, language


def scan(root, graph, *, include=(), exclude=(), id_patterns=(), list_unreferenced=False):
    """Inspect selected local files and compare their references to a graph."""
    root = Path(root)
    patterns = _patterns(id_patterns, graph.records)
    gaps, findings, units, unreferenced, disagreements = [], [], [], [], []
    all_ids, unknown, retired = set(), set(), set()
    files_scanned = 0
    for count, (path, relative, language) in enumerate(_files(root, include, exclude, gaps), 1):
        if count > MAX_FILES:
            gaps.append(_diagnostic('RDS603', '.', f'selected file count exceeds {MAX_FILES}'))
            break
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                raise OSError('not a regular file')
            with path.open('rb') as handle:
                raw = handle.read(MAX_BYTES + 1)
        except OSError:
            gaps.append(_diagnostic('RDS601', relative, 'cannot read regular source file'))
            continue
        if len(raw) > MAX_BYTES:
            gaps.append(_diagnostic('RDS602', relative, f'file exceeds {MAX_BYTES} bytes'))
            continue
        try:
            if language is None:
                raise ValueError('unsupported file extension')
            source = Source(raw.decode('utf-8-sig'))
            parsed = _units(language, source)
        except (ValueError, SyntaxError, tokenize.TokenError, RecursionError):
            gaps.append(_diagnostic('RDS600', relative, 'cannot parse source as supported test code'))
            continue
        files_scanned += 1
        for unit in parsed:
            location = {'file': relative, 'line': source.line(unit.anchor), 'unit': unit.name}
            refs = [{'id': rid, 'file': relative, 'line': line, 'kind': kind}
                    for line, rid, kind in _matches(source, unit.fragments, patterns)]
            if not refs:
                unreferenced.append(location)
                continue
            ids = {ref['id'] for ref in refs}
            units.append({**location, 'ids': sorted(ids), 'references': refs})
            all_ids.update(ids)
            tests, requirements = [], []
            for rid in sorted(ids):
                record = graph.records.get(rid)
                if record is None:
                    unknown.add(rid)
                    continue
                if record['status'] in ('superseded', 'obsolete'):
                    retired.add(rid)
                if record['type'] == 'tc':
                    tests.append(rid)
                if record['type'] in REQUIREMENTS:
                    requirements.append(rid)
            for test in tests:
                links = graph.records[test]['links']
                linked = set(links.get('verifies', [])) | set(links.get('validates', []))
                for requirement in requirements:
                    if requirement not in linked:
                        disagreements.append({**location, 'test_case': test, 'requirement': requirement})
                        findings.append(_diagnostic('RDS606', f"{relative}:{location['line']}",
                                                    f'{test} neither verifies nor validates {requirement}'))
    findings.extend(_diagnostic('RDS604', rid, 'referenced id not in the supplied graph') for rid in sorted(unknown))
    findings.extend(_diagnostic('RDS605', rid, 'reference to a superseded or obsolete record') for rid in sorted(retired))
    cases = {rid for rid, record in graph.records.items() if record['type'] == 'tc'}
    requirements = {rid for rid, record in graph.records.items() if record['type'] in REQUIREMENTS}
    graph_complete = graph.complete and not any(item['severity'] == 'error' for item in graph.diagnostics)
    result = {'scope': 'static_reference_only', 'complete': not gaps and graph_complete,
              'files_scanned': files_scanned, 'graph_complete': graph_complete,
              'graph_gaps': graph.gaps, 'graph_diagnostics': graph.diagnostics, 'gaps': gaps,
              'diagnostics': findings, 'limitations': list(LIMITATIONS), 'units': units,
              'requirements_unreferenced': sorted(requirements - all_ids), 'unknown_ids': sorted(unknown),
              'retired_ids': sorted(retired), 'test_cases_referenced': sorted(cases & all_ids),
              'test_cases_unreferenced': sorted(cases - all_ids), 'disagreements': disagreements,
              'unreferenced_count': len(unreferenced)}
    if list_unreferenced:
        result['unreferenced_units'] = unreferenced
    return result


def print_summary(report, stream, *, short=False):
    complete = 'complete' if report['complete'] else 'incomplete'
    print(f"Test code ({report['scope']}, {complete}): {len(report['units'])} units with references, "
          f"{report['unreferenced_count']} without; {len(report['disagreements'])} disagreements.", file=stream)
    if not short:
        for unit in report['units']:
            print(f"{unit['file']}:{unit['line']} {unit['unit']}", file=stream)
            for ref in unit['references']:
                print(f"  line {ref['line']}: {ref['id']} ({ref['kind']})", file=stream)
        for key in ('requirements_unreferenced', 'test_cases_referenced', 'test_cases_unreferenced'):
            print(f"{key}: {', '.join(report[key])}", file=stream)
        for unit in report.get('unreferenced_units', []):
            print(f"{unit['file']}:{unit['line']} {unit['unit']}: no reference", file=stream)
        for gap in report['graph_gaps']:
            print(f"warning {gap['code']} snapshot: {gap['detail']}", file=stream)
        for item in report['graph_diagnostics'] + report['diagnostics']:
            print('{severity} {code} {object}: {message}'.format(**item), file=stream)
    for item in report['gaps']:
        print('{severity} {code} {object}: {message}'.format(**item), file=stream)
    for limit in report['limitations']:
        print(limit, file=stream)


CSV_COLUMNS = ('file', 'line', 'unit', 'id', 'id_exists', 'id_type', 'id_status', 'kind')


def write_csv(report, graph, destination, *, excel=False):
    """Write one row per unit and id, using its first occurrence."""
    def rows():
        for unit in report['units']:
            seen = set()
            for ref in unit['references']:
                rid = ref['id']
                if rid not in seen:
                    seen.add(rid)
                    record = graph.records.get(rid, {})
                    yield (ref['file'], ref['line'], unit['unit'], rid, bool(record),
                           record.get('type'), record.get('status'), ref['kind'])
    rds_graph._write_csv(destination, CSV_COLUMNS, rows(), excel)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    command = parser.add_subparsers(dest='command', required=True).add_parser('scan')
    command.add_argument('--root', required=True, metavar='CODE_DIR')
    source = command.add_mutually_exclusive_group(required=True)
    source.add_argument('--records', metavar='DIR')
    source.add_argument('--snapshot', metavar='FILE')
    command.add_argument('--roles', metavar='FILE')
    command.add_argument('--project', metavar='FILE')
    for option in ('include', 'exclude', 'id-pattern'):
        command.add_argument('--' + option, action='append', default=[])
    command.add_argument('--list-unreferenced', action='store_true')
    command.add_argument('--json', action='store_true')
    command.add_argument('--csv', metavar='FILE')
    command.add_argument('--csv-excel', action='store_true')
    args = parser.parse_args(argv)
    if args.snapshot is not None and (args.roles is not None or args.project is not None):
        command.error('--roles and --project are only available with --records')
    try:
        graph = (rds_graph.load_snapshot(args.snapshot) if args.snapshot is not None else
                 rds_graph.load_records_dir(args.records, args.roles, args.project))
    except (OSError, UnicodeError):
        print('Cannot read standalone record input.', file=sys.stderr)
        return 1
    except rds_graph.GraphError as exc:
        print('{severity} {code} {object}: {message}'.format(**exc.diagnostic), file=sys.stderr)
        return 1
    try:
        report = scan(args.root, graph, include=args.include, exclude=args.exclude,
                      id_patterns=args.id_pattern, list_unreferenced=args.list_unreferenced)
    except re.error as exc:
        command.error(f'invalid --id-pattern: {exc}')
    failed = False
    if args.csv is not None:
        try:
            write_csv(report, graph, args.csv, excel=args.csv_excel)
        except rds_graph.GraphError as exc:
            report['diagnostics'].append(exc.diagnostic)
            failed = True
    stream = sys.stderr if args.csv == '-' else sys.stdout
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True), file=stream)
    else:
        print_summary(report, stream)
    return int(failed or not report['complete'])


if __name__ == '__main__':
    sys.exit(main())
