"""Structural document register checks shared by the host adapters."""
from collections import Counter, defaultdict
import csv
from datetime import date
import json
import os
from pathlib import Path
import re
import stat
import sys

from rds_hosts import BAD_SHAPE, HostError, array, canonical, expand_mapping, text, utc

FIELDS = ('document_id', 'title', 'revision', 'status', 'owner', 'approved_by', 'approved_at',
          'effective_date', 'approved_fingerprint')
COLUMNS = ('object',) + FIELDS + ('live_fingerprint', 'baseline_fingerprint')
CEILING = 'Structural only. This does not establish execution, approval or authenticated identity.'
MAX_BASELINE = 1024 * 1024


def register_mapping(mapping, host):
    try:
        expanded = expand_mapping(mapping, host)
        config = expanded['document_register']
        fields = config['fields']
        if set(fields) != set(FIELDS) or len({text(value) for value in fields.values()}) != len(FIELDS):
            raise ValueError('Missing or ambiguous field names')
        for key in ('approved_statuses', 'effective_statuses'):
            if not {text(value) for value in array(config[key])}:
                raise ValueError('Empty status group')
        if host == 'jira':
            text(config['jql'])
            content = array(config.get('content_fields', expanded.get('content_fields', [])))
            if not content or len(set(content)) != len(content):
                raise ValueError('Missing or duplicate content fields')
            if set(content) & {fields[key] for key in FIELDS if key not in ('title', 'document_id', 'revision')}:
                raise ValueError('Approval and status metadata cannot be content')
            for field in list(fields.values()) + content:
                if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', text(field)):
                    raise ValueError('Expected Jira field id')
            return dict(config, content_fields=content)
        return config
    except BAD_SHAPE:
        raise HostError('RDS722', 'Invalid register mapping: supply scope, distinct fields, statuses and Jira content ids.') from None


def scalar(value):
    if type(value) in (int, float):
        return str(value)
    if isinstance(value, str) and value.strip():
        return value
    return None


def day_or_time(value):
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        return date.fromisoformat(value).isoformat()
    return utc(value)


def sha256_text(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def baseline_path(directory, document, revision, kind):
    if not all(isinstance(part, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}', part)
               and '--' not in part and not part.endswith('.') for part in (document, revision)):
        raise HostError('RDS727', 'Unsafe baseline document id or revision.')
    root = Path(directory).absolute()
    if any(part.is_symlink() for part in (root, *root.parents)) or '..' in root.parts:
        raise HostError('RDS727', 'Refusing a symbolic link or parent traversal in the baseline path.')
    return root / f'{document}--{revision}.{kind}-baseline.json'


def save_page_baseline(directory, document, revision, capture):
    path = baseline_path(directory, document, revision, 'page')
    if path.exists() or path.is_symlink():
        raise HostError('RDS727', 'Refusing to overwrite an existing baseline.')
    value = dict(capture(), format='rds-page-baseline/1', document_id=document, revision=revision)
    try:
        directory = path.parent
        directory.mkdir(parents=True, exist_ok=True)
        baseline_path(directory, document, revision, 'page')
        with path.open('xb') as handle:
            handle.write(canonical(value) + b'\n')
    except OSError:
        raise HostError('RDS727', 'Could not create an exclusive baseline file.') from None
    return value


def _load_baseline(directory, row, kind, site):
    path = baseline_path(directory, row['document_id'], row['revision'], kind)
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(path, flags), 'rb') as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BASELINE:
                raise ValueError('Not a small regular file')
            raw = handle.read(MAX_BASELINE + 1)
        if len(raw) > MAX_BASELINE:
            raise ValueError('Too large')
        value = json.loads(raw)
        if (value['format'] != f'rds-{kind}-baseline/1' or value['document_id'] != row['document_id']
                or value['revision'] != row['revision'] or not sha256_text(value['fingerprint'])):
            raise ValueError('Not a matching baseline')
        if kind == 'page':
            if text(value['page_id']).lower().replace('-', '') != row['object'].lower().replace('-', ''):
                raise ValueError('Wrong page')
            utc(text(value['last_edited_time']))
        elif value['issue_key'] != row['object'] or value['site'] != site:
            raise ValueError('Wrong issue or site')
        utc(text(value['read_at']))
        return value['fingerprint']
    except (OSError, RecursionError) + BAD_SHAPE:
        raise HostError('RDS727', 'Baseline absent, unreadable, unsafe, oversized or not bound to this object.') from None


def check_rows(rows, config, read, baselines, kind, site):
    rows = sorted(rows, key=lambda row: row['object'])
    gaps = []

    def flag(code, obj, detail, severity='error'):
        gaps.append({'code': code, 'object': obj, 'detail': detail, 'severity': severity})

    pairs = Counter((row['document_id'], row['revision']) for row in rows
                    if row['document_id'] and row['revision'])
    effective = defaultdict(set)
    for row in rows:
        if row['status'] in config['effective_statuses'] and row['document_id'] and row['revision']:
            effective[row['document_id']].add(row['revision'])
    for row in rows:
        obj, doc, rev, state = (row[key] for key in ('object', 'document_id', 'revision', 'status'))
        active = state in config['effective_statuses']
        approved = active or state in config['approved_statuses']
        required = ('document_id', 'title', 'revision', 'status', 'owner')
        if active:
            required += ('effective_date',)
        for key in required:
            if not row[key]:
                flag('RDS723', obj, f'Missing required {key}.')
        if approved and not (row['approved_by'] and row['approved_at']):
            flag('RDS723', obj, 'Approved or effective status without approver or approval date.')
        stamps = {}
        for key in ('approved_at', 'effective_date'):
            if row[key] is not None:
                try:
                    stamps[key] = day_or_time(row[key])
                except BAD_SHAPE:
                    flag('RDS723', obj, f'Invalid {key}.')
        if len(stamps) == 2:
            start, end = stamps['approved_at'], stamps['effective_date']
            if min(len(start), len(end)) == 10:
                start, end = start[:10], end[:10]
            if end < start:
                flag('RDS724', obj, 'Effective date precedes approval date.')
        if doc and rev and pairs[doc, rev] > 1:
            flag('RDS724', obj, 'Found a duplicate document id and revision.')
        if active and doc and len(effective[doc]) > 1:
            flag('RDS724', obj, 'Found more than one effective revision.')
        recorded = row['approved_fingerprint']
        live = row['live_fingerprint']
        if approved and not sha256_text(recorded):
            flag('RDS725', obj, 'Approved content fingerprint is missing or malformed.')
        elif approved and live is not None and recorded != live:
            flag('RDS725', obj, 'Live content differs from the recorded approved fingerprint.')
        if set(row['owner']).intersection(row['approved_by']):
            flag('RDS726', obj, 'A recorded approver is also a recorded owner.', 'info')
        if baselines is not None and doc and rev:
            try:
                saved = _load_baseline(baselines, row, kind, site)
                row['baseline_fingerprint'] = saved
                if live is not None and live != saved:
                    flag('RDS727', obj, 'Live content differs from the saved baseline.')
            except HostError as error:
                flag(error.code, obj, error.detail)
    gaps = [dict(gap, severity='error') for gap in read.gaps] + gaps
    return {'format': 'rds-document-register/1', 'site': site, 'complete': read.complete,
            'passed': read.complete and not any(gap['severity'] == 'error' for gap in gaps),
            'ceiling': CEILING, 'gaps': gaps, 'rows': rows}


def actors(value, id_key):
    values = value if isinstance(value, list) else [value]
    return sorted({identifier for actor in values
                   if (identifier := scalar(actor.get(id_key) if isinstance(actor, dict) else actor))})


def register_arguments(parser):
    parser.add_argument('mapping')
    parser.add_argument('--baselines')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--csv')


def register_output(report, args):
    if args.csv:
        def cell(value):
            value = ';'.join(value) if isinstance(value, list) else '' if value is None else str(value)
            return "'" + value if value.lstrip(' ').startswith(('=', '+', '-', '@', '\t', '\r', '\n')) else value

        try:
            with open(args.csv, 'x', encoding='utf-8', newline='') as handle:
                writer = csv.writer(handle)
                writer.writerow(('complete', 'passed', 'ceiling') + COLUMNS)
                for row in report['rows'] or [{}]:
                    writer.writerow([cell(value) for value in (report['complete'], report['passed'], report['ceiling'])]
                                    + [cell(row.get(col)) for col in COLUMNS])
        except OSError:
            raise HostError('RDS700', 'Could not create the register CSV.') from None
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        print(f"Rows: {len(report['rows'])}; complete: {report['complete']}; passed: {report['passed']}.")
        print(report['ceiling'])
    for gap in report['gaps']:
        print(f"{gap['severity']} {gap['code']} {gap.get('object', '')} {gap['detail']}", file=sys.stderr)
    return int(not report['passed'])
