"""Preview and append change impact notes using the existing host write gates."""
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import urlencode

import rds_ghread as github
from rds_hosts import (BAD_SHAPE, Findings, HostError, array, canonical, comment_preview, credential,
                       cursor_pages, offset_pages, text)
from rds_impact import CEILING, TITLES, note_header, note_sections, note_tables, render_note
import rds_jira as jira
import rds_notion as notion

HEX = r'[0-9a-f]{64}'
JIRA_LIMIT = 32767
GITHUB_LIMIT = 65536
NOTION_CHUNK = 1900
NOTION_ITEMS = 100
NOTION_BYTES = 500000


def adf_text(value, *, code=False):
    node = {'type': 'text', 'text': value.replace('\n', r'\n').replace('\r', r'\r')}
    if code:
        node['marks'] = [{'type': 'code'}]
    return node


def paragraph(*nodes):
    return {'type': 'paragraph', 'content': list(nodes)}


def heading(value, level):
    return {'type': 'heading', 'attrs': {'level': level}, 'content': [adf_text(value)]}


def jira_body(report, previous):
    fp = report['fingerprint']
    nodes = [heading('Change impact analysis', 1)]
    nodes.extend(paragraph(adf_text(label + ': '), adf_text(value, code=True))
                 for label, value in note_header(report, previous))
    def row(kind, cells):
        return {'type': 'tableRow', 'content': [{'type': kind, 'content': [paragraph(adf_text(cell)) if cell
                                                                           else paragraph()]} for cell in cells]}

    def table(columns, cells):
        return {'type': 'table', 'content': [row('tableHeader', columns)] + [row('tableCell', r) for r in cells]}

    nodes.append(table(('Section', 'Items'), [(TITLES[key], str(len(rows))) for key, rows in note_sections(report)]))
    for number, (_key, title, columns, rows) in enumerate(note_tables(report), 1):
        nodes.append(heading(f'{number}. {title}', 2))
        nodes.append(table(columns, rows) if rows else paragraph(adf_text('None listed.')))
    nodes.append(heading('Suspect dispositions', 2))
    nodes.append(table(('Item', 'No impact + reason', 'Updated + reference', 'Pending'),
                       [(rid, '', '', '') for rid in sorted({item['id'] for item in report['suspect']})]))
    nodes.extend([paragraph(adf_text(f'rds-impact {fp}', code=True)), paragraph(adf_text(CEILING))])
    return {'body': {'type': 'doc', 'version': 1, 'content': nodes},
            'properties': [{'key': 'rds.impact', 'value': {'fingerprint': fp, 'previous': previous,
                           'change': report['change_id'], 'tool_version': report['tool_version']}}]}


def notion_body(obj, markdown, fp):
    content = f'rds-impact {fp}\n\n' + markdown
    # Bound both code points and UTF-16 units, including astral characters.
    parts, start, units = [], 0, 0
    for index, character in enumerate(content):
        width = 1 if ord(character) <= 0xffff else 2
        if units + width > NOTION_CHUNK:
            parts.append(content[start:index])
            start, units = index, 0
        units += width
    parts.append(content[start:])
    return {'parent': {'page_id': obj}, 'rich_text': [{'type': 'text', 'text': {'content': part}} for part in parts]}


def comment_body(kind, obj, report, previous):
    if kind == 'jira':
        body = jira_body(report, previous)
        fits = len(canonical(body)) <= JIRA_LIMIT
    elif kind == 'notion':
        body = notion_body(obj, render_note(report, previous), report['fingerprint'])
        fits = len(body['rich_text']) <= NOTION_ITEMS and len(canonical(body)) <= NOTION_BYTES
    else:
        body = {'body': '<!-- rds-impact fingerprint=' + report['fingerprint'] + ' -->\n\n' + render_note(report, previous)}
        fits = len(body['body'].encode('utf-8')) <= GITHUB_LIMIT
    if not fits:
        raise HostError('RDS825', 'Comment exceeds the size limit; use a file: directory target.')
    return body


def history_error():
    return HostError('RDS826', 'Could not read the target and its complete comment history; no append attempted.')


def confirmation_error():
    return HostError('RDS828', 'Append could not be verified at the target. Do not retry blindly.')


def marker(value, *, github_style=False):
    pattern = (r'<!-- rds-impact fingerprint=(' + HEX + r') -->' if github_style else r'rds-impact (' + HEX + r')')
    match = re.search(r'^' + pattern + r'$', value, re.M)
    prev = re.search(r'^- Previous fingerprint: `(' + HEX + r')`$', value, re.M)
    return match[1] if match else None, prev[1] if prev else None


def jira_property(comment):
    for item in array(comment.get('properties', [])):
        if item['key'] == 'rds.impact':
            return item['value']
    return None


def jira_fingerprints(client, path, comment):
    cid = text(comment['id'])
    if not re.fullmatch(r'[1-9][0-9]*', cid):
        raise ValueError('invalid comment id')
    value = '\n'.join(''.join(child['text'] for child in block.get('content', []) if child['type'] == 'text')
                      for block in array(comment['body']['content']))
    fp, _ = marker(value)
    previous = re.search(r'^Previous fingerprint: (' + HEX + r')$', value, re.M)
    prop = jira_property(comment)
    if prop is None and not fp and 'properties' not in comment:
        try:
            prop = client.request('GET', f'{path}/{cid}/properties/rds.impact')['value']
        except HostError as error:
            if error.status != 404:
                raise
    if prop is not None:
        prior = prop.get('previous')
        actual = text(prop['fingerprint'])
        if not re.fullmatch(HEX, actual) or fp and actual != fp or prior is not None and not re.fullmatch(HEX, prior):
            raise ValueError('invalid or inconsistent impact property')
        return actual, prior
    return fp, previous[1] if previous else None


def notion_comments(client, obj):
    findings = Findings()

    def fetch(cursor):
        params = dict(block_id=obj, page_size=100)
        if cursor is not None:
            params['start_cursor'] = cursor
        return client.request('GET', '/v1/comments?' + urlencode(params))

    rows = list(cursor_pages(fetch, 'results', notion.continuation, findings, obj))
    if not findings.complete:
        raise history_error()
    return rows


def github_history(obj, runner):
    repo, number = obj.split('#')
    root = 'repos/' + repo
    if github._get(f'{root}/pulls/{number}', runner)['number'] != int(number):
        raise ValueError('not the requested pull request')
    pages = array(github._get(f'{root}/issues/{number}/comments?per_page=100', runner, paginate=True))
    if not pages:
        raise ValueError('no comment page')
    return [marker(item['body'], github_style=True) for page in pages for item in array(page)]


def comment_history(kind, obj, host, runner):
    try:
        if kind == 'jira':
            path = jira.API + '/issue/' + obj + '/comment'
            findings = Findings()
            rows = list(offset_pages(lambda start: host.request('GET', path + '?' + urlencode(
                {'startAt': start, 'maxResults': 100, 'expand': 'properties', 'orderBy': 'created'})),
                'comments', findings, obj))
            if not findings.complete:
                raise history_error()
            return [jira_fingerprints(host, path, row) for row in rows]
        if kind == 'notion':
            return [marker(notion.rich_text(row['rich_text'])) for row in notion_comments(host, obj)]
        return github_history(obj, runner)
    except (HostError,) + BAD_SHAPE:
        raise history_error() from None


def append_comment(kind, site, obj, body, transport, host, runner, fingerprint):
    if kind == 'jira':
        try:
            result = jira.add_comment(site, obj, body['body'], transport, True, fingerprint=fingerprint,
                                      properties=body['properties'])
            cid = result['comment_id']
            if not re.fullmatch(r'[1-9][0-9]*', cid):
                raise ValueError('invalid comment id')
            path = f'{jira.API}/issue/{obj}/comment/{cid}'
            observed = host.request('GET', path + '?expand=properties')
            prop = jira_property(observed)
            if prop is None:
                prop = host.request('GET', path + '/properties/rds.impact')['value']
            verified = observed['id'] == cid and observed['body'] == body['body'] and prop == body['properties'][0]['value']
        except (HostError,) + BAD_SHAPE:
            raise confirmation_error() from None
    elif kind == 'notion':
        try:
            result = notion.add_comment(obj, body['rich_text'], transport, True, fingerprint=fingerprint)
            cid = result['comment_id']
            expected = notion.rich_text(body['rich_text'])
            verified = any(notion.notion_id(row['id']) == cid and notion.rich_text(row['rich_text']) == expected
                           for row in notion_comments(host, obj))
        except (HostError,) + BAD_SHAPE:
            raise confirmation_error() from None
    else:
        repo, number = obj.split('#')
        try:
            posted = json.loads(runner(['gh', 'api', '--hostname', 'github.com', '--method', 'POST', '--raw-field',
                                        'body=' + body['body'], f'repos/{repo}/issues/{number}/comments']))
            cid = posted['id']
            if type(cid) is not int or cid < 1:
                raise ValueError('invalid comment id')
            observed = github._get(f'repos/{repo}/issues/comments/{cid}', runner)
            verified = observed['id'] == cid and observed['body'] == body['body']
        except (HostError, OSError, subprocess.SubprocessError) + BAD_SHAPE:
            raise confirmation_error() from None
    if not verified:
        raise confirmation_error()
    return dict(written=True, comment_id=cid)


def verify_preview(site, obj, body, write, fingerprint):
    try:
        return comment_preview(site, obj, body, write, fingerprint)
    except HostError as error:
        raise HostError('RDS824', error.detail) from None


def file_target(obj, report, write, fingerprint):
    directory = Path(obj).resolve()
    fp = report['fingerprint']
    prefix = 'impact-' + fp[:12]
    note, data = directory / (prefix + '.md'), directory / (prefix + '.json')
    previous = None
    try:
        if not directory.is_dir():
            raise OSError('not a directory')
        names = [path for path in directory.glob('impact-*.json') if path != data and not path.is_symlink()
                 and path.is_file() and re.fullmatch(r'impact-[0-9a-f]{12}\.json', path.name)
                 and path.with_suffix('.md').is_file() and not path.with_suffix('.md').is_symlink()]
        for path in sorted(names, key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True):
            existing = json.loads(path.read_text(encoding='utf-8'))
            old = existing.get('fingerprint') if isinstance(existing, dict) else None
            if isinstance(old, str) and re.fullmatch(HEX, old) and path.stem == 'impact-' + old[:12]:
                previous = old
                break
        body = {'markdown': render_note(report, previous), 'report': dict(report, previous_fingerprint=previous)}
        result = verify_preview('file', str(directory), body, write, fingerprint)
        if write:
            if any(path.exists() or path.is_symlink() for path in (note, data)):
                raise FileExistsError
            with note.open('x', encoding='utf-8', newline='\n') as handle:
                handle.write(body['markdown'])
            with data.open('xb') as handle:
                handle.write(canonical(body['report']) + b'\n')
            result['written'] = True
        return dict(result, files=[str(note), str(data)], previous_fingerprint=previous)
    except (OSError, ValueError):
        raise HostError('RDS823', 'Cannot create or inspect the note pair; existing files are never overwritten.') from None


def parse_target(target):
    kind, colon, obj = target.partition(':')
    try:
        if not colon or not obj:
            raise ValueError('missing object')
        if kind in ('jira', 'jira-fields'):
            jira.validate_issue_key(obj)
        elif kind in ('notion', 'notion-fields'):
            notion.notion_id(obj)
        elif kind == 'github':
            repo, sep, number = obj.partition('#')
            if not sep or not re.fullmatch(r'[1-9][0-9]*', number):
                raise ValueError('invalid PR number')
            github._repository(repo)
        elif kind != 'file':
            raise ValueError('invalid scheme')
        return kind, obj
    except (ValueError, HostError):
        raise HostError('RDS827', 'Invalid note target. Use file, Jira, Notion, GitHub PR or a draft-field target.') from None


def write_note(target, report, *, transport=None, runner=github.run_gh, write=False, fingerprint=None, mapping=None):
    kind, obj = parse_target(target)
    field_target = kind.endswith('-fields')
    if field_target != (mapping is not None):
        raise HostError('RDS827', 'Only draft-field targets require and accept --mapping.')
    fp = report['fingerprint']
    if kind == 'file':
        result = file_target(obj, report, write, fingerprint)
    elif field_target:
        values = {'impact_note': render_note(report)}
        args = (credential('RDS_JIRA_SITE'), obj, values, mapping, transport) if kind == 'jira-fields' else (
            obj, values, mapping, transport)
        operation = jira.update_draft_fields if kind == 'jira-fields' else notion.update_draft_fields
        preview = operation(*args)
        verify_preview(preview['site'], preview['object'], preview['body'], write, fingerprint)
        result = operation(*args, write=True, fingerprint=preview['fingerprint']) if write else preview
        result['previous_fingerprint'] = None
    else:
        comment_body(kind, obj, report, None)  # Reject oversize before a host read as well as after it.
        site, host = None, None
        if kind == 'jira':
            client = jira.Jira(transport)
            site, host = client.site, client.client
        elif kind == 'notion':
            site, host = notion.SITE, notion.Notion(transport).client
        else:
            site = github.SITE
        history = comment_history(kind, obj, host, runner)
        duplicate = next((entry for entry in reversed(history) if entry[0] == fp), None)
        previous = duplicate[1] if duplicate else next((old for old, _ in reversed(history) if old), None)
        body = comment_body(kind, obj, report, previous)
        result = verify_preview(site, obj, body, write, fingerprint)
        result.update(previous_fingerprint=previous, deduplicated=bool(duplicate))
        if duplicate:
            result['message'] = 'This analysis fingerprint is already present; no comment appended.'
        elif write:
            result.update(append_comment(kind, site, obj, body, transport, host, runner, result['fingerprint']))
    return dict(result, target=target, analysis_fingerprint=fp, limitations=CEILING)
