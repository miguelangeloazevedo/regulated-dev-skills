"""Shared, standard-library transport and snapshot contract for host readers."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from rds_yaml import YamlError, parse

VERSION = '0.4.0'
_HERE = Path(__file__).resolve().parent
# This repository's tools/ use its presets/; a copy made by /setup (tools/rds/) uses only the
# presets/ copied beside it. No other folder is searched, so a stray presets tree is never picked up.
PRESETS = (_HERE.parent / 'presets'
           if _HERE.name == 'tools' and (_HERE.parent / 'skills' / 'gates' / 'setup' / 'scripts').is_dir()
           else _HERE / 'presets')


class HostError(RuntimeError):
    def __init__(self, code, detail, status=None):
        super().__init__(f'{code}: {detail}')
        self.code, self.detail, self.status = code, detail, status


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(',', ':'), allow_nan=False).encode('utf-8')


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def revision(fields, links, external_refs=()):
    return digest({'fields': fields, 'links': {k: sorted(set(v)) for k, v in links.items()},
                   'external_refs': sorted(external_refs, key=canonical)})


def utc(value=None):
    if value is None:
        return datetime.now(timezone.utc).isoformat()
    value = re.sub(r'([+-]\d{2})(\d{2})$', r'\1:\2', value.replace('Z', '+00:00'))
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError('Missing time zone')
    return stamp.astimezone(timezone.utc).isoformat()


def credential(name):
    value = os.environ.get(name)
    if not value:
        raise HostError('RDS709', name)
    return value


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward credentials to a different endpoint.
        return None


def urllib_transport(method, url, headers, body):
    data = canonical(body) if body is not None else None
    request = Request(url, data=data, headers=headers, method=method)
    try:
        with build_opener(NoRedirect()).open(request, timeout=30) as response:
            return response.status, response.headers, response.read()
    except HTTPError as error:
        with error:
            return error.code, error.headers, None


def retry_delay(headers, attempt):
    value = next((v for k, v in headers.items() if k.lower() == 'retry-after'), None)
    if value is not None:
        try:
            return max(0, int(value))
        except (ValueError, TypeError):
            try:
                return max(0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
            except (ValueError, TypeError, OverflowError):
                pass
    return 2 ** attempt


class Client:
    def __init__(self, base, headers, transport=None, sleep=time.sleep):
        self.base = base
        self.headers = {'Accept': 'application/json', 'Content-Type': 'application/json', **headers}
        self.transport = transport if transport is not None else urllib_transport
        self.sleep = sleep

    def request(self, method, path, body=None, *, retry=True, allow_empty=False, json_string=False):
        if not path.startswith('/') or path.startswith('//'):
            raise HostError('RDS700', 'Invalid endpoint path.')
        for attempt in range(3):
            try:
                status, headers, response = self.transport(method, self.base + path, dict(self.headers), body)
                if 200 <= status < 300:
                    if allow_empty and status == 204 and response in (None, '', b''):
                        return {}
                    if isinstance(response, (bytes, str)):
                        response = json.loads(response)
                    if json_string:
                        return text(response)
                    if not isinstance(response, (dict, list)):
                        raise ValueError('Expected JSON object or array')
                    return response
                if retry and status in (429, 503) and attempt < 2:
                    delay = retry_delay(headers, attempt)
                    # Do not retry sooner than instructed, even on a long wait.
                    if delay <= 30:
                        self.sleep(delay)
                        continue
                raise HostError('RDS700', f'Host returned HTTP {status}.', status=status)
            except (OSError, HTTPException, ValueError, TypeError):
                # Transport exceptions and response bodies may carry secrets.
                raise HostError('RDS700', 'Transport or JSON decoding failed.') from None
        raise AssertionError('unreachable')


class Findings:
    def __init__(self):
        self.gaps = []
        self.complete = True

    def add(self, code, obj, detail, severity='error'):
        self.gaps.append({'code': code, 'detail': f'{obj}: {detail}'})
        if severity == 'error':
            self.complete = False

    def failed(self, obj, error):
        self.add(error.code, obj, error.detail)

    def malformed(self, obj):
        self.add('RDS701', obj, 'Missing or malformed response data.')


BAD_SHAPE = (KeyError, TypeError, ValueError, AttributeError)


def array(value):
    if not isinstance(value, list):
        raise ValueError('Expected array')
    return value


def text(value):
    if not isinstance(value, str) or not value:
        raise ValueError('Expected non-empty text')
    return value


def cursor_pages(fetch, items, continuation, findings, obj):
    """Yield all readable items; callbacks decode each host's cursor contract."""
    token = None
    seen = set()
    while True:
        try:
            page = fetch(token)
            yield from array(page[items])
            more, token = continuation(page)
            if not more:
                return
            if not isinstance(token, str) or not token or token in seen:
                findings.add('RDS701', obj, 'Pagination did not provide a new cursor.')
                return
            seen.add(token)
        except HostError as error:
            findings.failed(obj, error)
            return
        except BAD_SHAPE:
            findings.malformed(obj)
            return


def offset_pages(fetch, items, findings, obj):
    offset = 0
    while True:
        try:
            page = fetch(offset)
            values = array(page[items])
            if page['startAt'] != offset:
                raise ValueError('Unexpected offset')
            yield from values
            end = offset + len(values)
            last = page.get('isLast')
            total = page.get('total')
            if last is True or (last is None and type(total) is int and end == total):
                if total is not None and end < total:
                    raise ValueError('Premature last page')
                return
            if not values or (last is not False and type(total) is not int) or (total is not None and end >= total):
                raise ValueError('Pagination cannot continue')
            offset = end
        except HostError as error:
            findings.failed(obj, error)
            return
        except BAD_SHAPE:
            findings.malformed(obj)
            return


def load_mapping(path):
    try:
        path = Path(path)
        raw = path.read_text(encoding='utf-8')
        return parse(raw) if path.suffix.lower() in ('.yml', '.yaml') else json.loads(raw)
    except (OSError, ValueError, YamlError):
        raise HostError('RDS702', 'Could not read the mapping as JSON or restricted YAML.') from None


def merge(default, override):
    result = dict(default)
    for key, value in override.items():
        if isinstance(value, dict) and value and isinstance(result.get(key), dict):
            result[key] = merge(result[key], value)
        else:
            result[key] = value
    return result


def expand_mapping(mapping, host):
    try:
        override = dict(mapping)
        name = override.pop('extend', None)
        result = {'format': 'rds-host-mapping/1', 'host': host}
        if name is not None:
            if not re.fullmatch(r'[a-z][a-z0-9-]*', name):
                raise ValueError('Invalid preset name')
            result.update(load_mapping(PRESETS / host / (name + '.json')))
        result = merge(result, override)
        if result['format'] != 'rds-host-mapping/1' or result['host'] != host:
            raise ValueError('Invalid mapping format or host')
        return result
    except BAD_SHAPE:
        raise HostError('RDS702', 'Invalid mapping format, host or preset.') from None


def normal_record(key, record_type, title, status, host_status, host, url, **metadata):
    return {'id': key, 'type': record_type, 'title': title, 'status': status,
            'host_status': host_status, 'links': {}, 'external_refs': [], 'stale': False,
            'roles': [], 'fields': {}, 'url': url, 'source': host,
            'host': dict(key=key, status=host_status, url=url, **metadata)}


def snapshot(mapping, host, site, findings, records, *, events=(), unmapped=(), **source):
    return {'format': 'rds-snapshot/1', 'source': dict(host=host, site=site,
            preset=mapping.get('preset'), mapping_sha256=digest(mapping), read_at=utc(),
            tool_version=VERSION, **source), 'complete': findings.complete,
            'gaps': sorted(findings.gaps, key=canonical), 'records': sorted(records, key=lambda r: r['id']),
            'events': sorted(events, key=lambda e: (e['record'], e['at'] or '')),
            'unmapped': sorted(unmapped, key=lambda r: r['key'])}


def write_snapshot(value, directory):
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    data = canonical(value) + b'\n'
    (root / 'snapshot.json').write_bytes(data)
    (root / 'MANIFEST.sha256').write_bytes(hashlib.sha256(data).hexdigest().encode('ascii') + b'  snapshot.json\n')


def comment_preview(site, target, body, write, fingerprint):
    preview = {'site': site, 'object': target, 'body': body}
    fp = digest(preview)
    if write is True and (not isinstance(fingerprint, str) or not fingerprint.isascii()
                          or not hmac.compare_digest(fp, fingerprint)):
        raise HostError('RDS708', 'Write refused: supply the matching dry-run fingerprint.')
    return dict(preview, fingerprint=fp, written=False)


def print_gaps(gaps):
    for gap in gaps:
        severity = 'warning' if gap['code'] == 'RDS705' else 'error'
        print(f"{severity} {gap['code']} {gap['detail']}", file=sys.stderr)


def cli_error(error):
    print(f'error {error.code} {error.detail}', file=sys.stderr)
    return 2
