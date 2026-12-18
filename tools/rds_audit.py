#!/usr/bin/env python3
"""Read audit evidence and identify items for human review."""
import argparse
from collections import defaultdict
import csv
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from rds_hosts import HostError, VERSION, canonical, load_mapping, urllib_transport
from rds_jira import Jira, prepare_mapping
from rds_yaml import YamlError, parse, split_frontmatter
from validate import LINKS, revision_hash

LIMITATIONS = (
    'Structural review items only: do not establish execution, approval or authenticated identity.',
    'Host completeness is not established; reading a trail does not make it compliant.',
    'Tamper evidence depends on where the digest is kept; no signing or timestamp authority.',
    'Record dates are declarations; applicability depends on the regulated purpose of the records.',
    'Bundles contain personal data; apply the adopting organisation’s retention and access rules.',
)
ACTIONS = frozenset('create modify delete transition link unlink approve sign review review_dismissed '
                    'force_push base_change merge comment comment_edit'.split())
SOURCE_OPTIONS = ('repo', 'branch', 'records', 'roles', 'github_pr', 'jira_snapshot',
                  'jira_mapping', 'notion_snapshot')
CHANGE = {'create', 'modify', 'delete', 'link', 'unlink'}
FORMAT = 'rds-audit/1'
SHAPE = (OSError, ValueError, TypeError, KeyError, AttributeError, YamlError, HostError)


def run_command(args):
    env = dict(os.environ, GIT_NO_LAZY_FETCH='1', GIT_OPTIONAL_LOCKS='0', GH_PROMPT_DISABLED='1')
    if args[0] == 'git':
        env['GIT_ALLOW_PROTOCOL'] = ''
    result = subprocess.run(args, capture_output=True, env=env, timeout=120)
    if result.returncode:
        raise ValueError(f'{args[0]} read failed (exit {result.returncode}).')
    return result.stdout


def stamp(value):
    if not isinstance(value, str) or 'T' not in value:
        return None
    try:
        return datetime.fromisoformat(re.sub(r'([+-]\d{2})(\d{2})$', r'\1:\2', value.replace('Z', '+00:00')))
    except ValueError:
        return None


def identity(value):
    if isinstance(value, str):
        value = {'id': value, 'name': value}
    value = value or {}
    identifier = value.get('id', value.get('login'))
    name = value.get('name', value.get('login'))
    hint = str(value.get('type', '')).lower()
    if hint in {'app', 'bot', 'automation'} or any(str(x).lower().endswith('[bot]') for x in (identifier, name)):
        kind = 'automation'
    elif hint in {'user', 'person', 'atlassian', 'customer', 'human'}:
        kind = 'human'
    else:
        kind = 'unknown'
    return {'id': str(identifier) if identifier is not None else None, 'name': name, 'kind': kind}


def event(source, record, at, actor, action, field=None, old=None, new=None, reason=None, host_id=None,
          *, zone_known=True):
    when = stamp(at)
    zone = when.strftime('%z') if when and when.utcoffset() is not None else ''
    if zone:
        zone = zone[:3] + ':' + zone[3:]
    return dict(source=source, record=record, at=when.astimezone(timezone.utc).isoformat() if zone else None,
                at_zone=(zone or None) if zone_known else None, actor=identity(actor), action=action,
                field=field, old=old, new=new, reason=reason, host_id=str(host_id) if host_id is not None else None)


def finding(code, severity, detail, e=None, *, source='', record=''):
    e = e or {}
    actor = e.get('actor', {})
    return dict(code=code, severity=severity, source=e.get('source', source), record=e.get('record', record),
                at=e.get('at'), actor=actor.get('id') or actor.get('name'), action=e.get('action'),
                field=e.get('field'), detail=detail)


class Trail:
    def __init__(self):
        self.events = []
        self.raw = {}
        self.sources = {}
        self.selectors = {}
        self.read_at = datetime.now(timezone.utc).isoformat()
        self.roles = []
        self.sequence = []

    def start(self, name, **scope):
        meta = dict(scope=scope, complete=True, gaps=[], records={}, host_times=[])
        self.sources[name] = meta
        return meta

    def retain(self, source, data):
        self.raw[f'{source}-{len(self.raw):06d}'] = data if isinstance(data, bytes) else canonical(data)
        return data

    def gap(self, source, detail):
        self.sources[source]['complete'] = False
        self.sources[source]['gaps'].append(detail)


def load_record(blob):
    text = blob.decode('utf-8')
    header, body, _ = split_frontmatter(text)
    fields = parse(header)
    if not isinstance(fields, dict) or not isinstance(fields.get('id'), str) or not fields['id']:
        raise ValueError('Record identity is unavailable.')
    for key in LINKS:
        value = fields.get(key)
        if isinstance(value, str):
            fields[key] = [value]
        elif value is not None and (not isinstance(value, list) or not all(isinstance(x, str) for x in value)):
            raise ValueError('Record link values are unavailable.')
    return dict(fields, body=body, content_revision=revision_hash(text))


def record_files(trail, root, roles):
    root = Path(root)
    meta = trail.start('records', path=str(root.resolve()))
    if not root.is_dir():
        raise ValueError('Records directory is unavailable.')
    for path in sorted(root.rglob('*.md')):
        try:
            record = load_record(trail.retain('records', path.read_bytes()))
            rid = record['id']
            if rid in meta['records']:
                raise ValueError('Duplicate record.')
            relative = path.relative_to(root).as_posix()
            meta['records'][rid] = dict(record, path=relative)
            for field, action in (('approval', 'approve'), ('signed_by', 'sign')):
                block = record.get(field)
                if isinstance(block, dict):
                    person = block.get('by')
                    trail.events.append(event('records', rid, None, person if isinstance(person, str) else None,
                                              action, field=field, new=block, host_id=f'{relative}:{field}'))
        except SHAPE:
            trail.gap('records', f'Record unreadable or duplicated: {path.relative_to(root)}.')
    if roles:
        names = parse(trail.retain('roles', Path(roles).read_bytes()).decode())['roles']
        if not isinstance(names, dict) or any(not isinstance(group, list) or
                not all(isinstance(item, str) for item in group) for group in names.values()):
            raise ValueError('Invalid roles file.')
        trail.roles = sorted({item for group in names.values() for item in group})


def git_source(trail, repo, records, branch, runner):
    repo = str(Path(repo).resolve())
    meta = trail.start('git', repo=repo)

    def read(*args):
        return trail.retain('git', runner(['git', '--no-pager', '-C', repo, *args]))

    top = Path(read('rev-parse', '--show-toplevel').decode().strip())
    if records:
        try:
            paths = [Path(records).resolve().relative_to(top).as_posix()]
        except ValueError:
            paths = ['quality/records', 'records']
    else:
        paths = ['quality/records', 'records']
    if branch and not re.fullmatch(r'(?:refs/heads/)?[A-Za-z0-9][A-Za-z0-9._/-]*', branch):
        raise ValueError('Invalid local branch.')
    ref = ('refs/heads/' + branch if not branch.startswith('refs/heads/') else branch) if branch else (
        read('rev-parse', '--symbolic-full-name', 'HEAD').decode().strip())
    if not ref.startswith('refs/heads/'):
        raise ValueError('Name a local branch; detached HEAD is not a branch.')
    meta['scope'].update(branch=ref, paths=paths)
    head = read('rev-parse', '--verify', '--end-of-options', ref + '^{commit}').decode().strip()
    if read('rev-parse', '--is-shallow-repository').strip() == b'true':
        trail.gap('git', 'Shallow repository; earlier history is unavailable.')
    meta['commits'] = read('log', '--format=%H', head).decode().splitlines()
    meta['changes'] = []
    # Fix the tip for all reads; first-parent states form one sequence on this branch.
    log = read('--literal-pathspecs', 'log', '--first-parent', '--full-history', '--reverse',
               '-z', '--format=%H%x00%an%x00%ae%x00%aI%x00%cn%x00%ce%x00%cI%x00%B', head, '--', *paths)
    chunks = log.decode().split('\0')
    state = {}
    for index in range(0, len(chunks) - 1, 8):
        sha, an, ae, authored, cn, ce, committed, message = chunks[index:index + 8]
        author = {'id': ae, 'name': an}
        committer = {'id': ce, 'name': cn}
        diff = read('--literal-pathspecs', 'show', '--format=', '--diff-merges=first-parent',
                    '--no-renames', '--name-status', '-z', sha, '--', *paths).decode().split('\0')
        # Compute per-record before/after values from the first-parent branch state.
        for status, path in zip(diff[::2], diff[1::2]):
            if not path.endswith('.md'):
                continue
            old = state.get(path)
            try:
                new = None if status == 'D' else load_record(read('show', sha + ':' + path))
            except SHAPE + (subprocess.TimeoutExpired,):
                trail.gap('git', f'Record revision unreadable: {sha}:{path}.')
                state.pop(path, None)
                continue
            state[path] = new
            pairs = [(old, new)] if not old or not new or old['id'] == new['id'] else [(old, None), (None, new)]
            for before, after in pairs:
                if before is None and after is None:
                    continue
                rid = (after or before)['id']
                meta['records'][rid] = after or before
                change = dict(record=rid, before=before, after=after, sha=sha, path=path, author=author,
                              authored=authored, committer=committer, at=committed, message=message.strip())
                meta['changes'].append(change)
                trail.events.extend(git_events(change))


def git_events(change):
    old, new = change['before'], change['after']
    before, after = old or {}, new or {}
    common = dict(reason=change['message'], host_id=change['sha'])
    args = ('git', change['record'], change['at'])
    if not old or not new:
        yield event(*args, change['author'], 'create' if new else 'delete', old=before.get('content_revision'),
                    new=after.get('content_revision'), **common)
    if not new:
        return
    for field in sorted((before.keys() | after.keys()) - {'id', 'content_revision'}):
        prior, current = before.get(field), after.get(field)
        if prior == current or (not old and field not in {'approval', 'signed_by'}):
            continue
        action = {'status': 'transition', 'approval': 'approve', 'signed_by': 'sign'}.get(field, 'modify')
        person = change['author']
        if action in {'approve', 'sign'}:
            if isinstance(current, dict) and current.get('by'):
                person = current['by']
            else:
                action = 'modify'
        if field in LINKS:
            for item in prior or []:
                if item not in (current or []):
                    yield event(*args, person, 'unlink', field, old=item, **common)
            for item in current or []:
                if item not in (prior or []):
                    yield event(*args, person, 'link', field, new=item, **common)
            continue
        yield event(*args, person, action, field, prior, current, **common)


def json_stream(data):
    decoder = json.JSONDecoder()
    rest = data.decode().lstrip()
    while rest:
        value, end = decoder.raw_decode(rest)
        yield value
        rest = rest[end:].lstrip()


def github_source(trail, target, runner):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+#[1-9][0-9]*', target):
        raise ValueError('Expected OWNER/REPO#NUMBER.')
    repo, number = target.split('#')
    meta = trail.start('github', pr=target)
    meta['records'][target] = {}

    def read(path, paginate=False, commits=False):
        endpoint = f'repos/{repo}/{path}'
        args = ['gh', 'api', '--method', 'GET', endpoint + ('?per_page=100' if paginate else '')]
        if paginate:
            args.append('--paginate')
        if commits:
            # Exclude commit verification at the command boundary, including from raw evidence.
            args.extend(['--jq', 'map(del(.commit.verification))'])
        data = runner(args)
        pages = list(json_stream(data))
        if not paginate and len(pages) == 1 and isinstance(pages[0], dict):
            trail.retain('github', data)
            return pages[0]
        if paginate and pages and all(isinstance(page, list) for page in pages):
            rows = [row for page in pages for row in page]
            # Apply the same exclusion to injected runners which don't apply the CLI filter.
            if commits and any('verification' in row.get('commit', {}) for row in rows):
                for row in rows:
                    row.get('commit', {}).pop('verification', None)
                data = canonical(rows)
            trail.retain('github', data)
            return rows
        raise ValueError('Unexpected response shape.')

    pr = read(f'pulls/{number}')
    timeline = read(f'issues/{number}/timeline', True)
    reviews = read(f'pulls/{number}/reviews', True)
    commits = read(f'pulls/{number}/commits', True, commits=True)
    if len(commits) >= 250 or (isinstance(pr.get('commits'), int) and pr['commits'] != len(commits)):
        trail.gap('github', 'PR commit endpoint may be truncated or the PR changed during the read.')
    if pr.get('merged') and not any(item.get('event') == 'merged' for item in timeline):
        trail.gap('github', 'The PR reports a merge but its timeline does not show one.')
    mapping = {'review_dismissed': 'review_dismissed', 'head_ref_force_pushed': 'force_push',
               'base_ref_changed': 'base_change', 'merged': 'merge', 'commented': 'comment',
               'closed': 'transition', 'reopened': 'transition'}
    dismissed, timeline_reviews = {}, {}
    e = trail.events
    e.append(event('github', target, pr.get('created_at'), pr.get('user'), 'create', host_id='pr'))
    for item in timeline:
        kind = item.get('event')
        if kind == 'reviewed':
            timeline_reviews[str(item.get('id'))] = item
        if kind not in mapping:
            continue
        action = mapping[kind]
        field, old, new, reason = None, None, None, None
        if action == 'force_push':
            field, old, new = 'head', (item.get('before_commit') or {}).get('sha'), (item.get('after_commit') or {}).get('sha')
        elif action == 'base_change':
            field, old, new = 'base', item.get('previous_ref'), item.get('current_ref')
        elif action == 'review_dismissed':
            field = 'review'
            value = item.get('dismissed_review') or {}
            new, reason = str(value.get('review_id')), value.get('dismissal_message')
            dismissed[new] = value.get('state', '').lower()
        elif action == 'comment':
            field, new = 'comment', item.get('body')
        elif action == 'transition':
            field, new = 'state', kind
        elif action == 'merge':
            field, new = 'head', (pr.get('head') or {}).get('sha')
        e.append(event('github', target, item.get('created_at'), (pr.get('merged_by') or item.get('actor'))
                       if action == 'merge' else (item.get('actor') or item.get('user')), action,
                       field, old, new, reason, 'timeline:' + str(item['id'])))
    if pr.get('merged_at') and not any(item['action'] == 'merge' for item in e if item['record'] == target):
        e.append(event('github', target, pr['merged_at'], pr.get('merged_by'), 'merge', 'head',
                       new=(pr.get('head') or {}).get('sha'), host_id='pr:merged'))
    review_ids = {str(r['id']) for r in reviews if r.get('submitted_at')}
    if (set(timeline_reviews) | set(dismissed)) - review_ids:
        trail.gap('github', 'Timeline refers to a review missing from the submitted reviews endpoint.')
    for review in reviews:
        rid = str(review['id'])
        if not review.get('submitted_at') and str(review.get('state')).lower() == 'pending':
            continue
        state = str(review['state']).lower()
        if state == 'dismissed':
            state = dismissed.get(rid) or str(timeline_reviews.get(rid, {}).get('state', '')).lower()
            if state not in {'approved', 'changes_requested', 'commented'}:
                trail.gap('github', 'Original state of a dismissed review is unavailable.')
        e.append(event('github', target, review.get('submitted_at'), review.get('user'),
                       'approve' if state == 'approved' else 'review', 'review', new=review.get('commit_id'),
                       reason=review.get('body'), host_id='review:' + rid))
    for commit in commits:
        detail = commit['commit']
        author = detail.get('author') or {}
        e.append(event('github', target, author.get('date'), commit.get('author') or author, 'modify',
                       'commit', new=commit['sha'], reason=detail.get('message'), host_id='commit:' + commit['sha']))


def snapshot_source(trail, host, value):
    if value.get('format') != 'rds-snapshot/1' or value['source']['host'] != host:
        raise ValueError('Unexpected snapshot host or format.')
    source = value['source']
    meta = trail.sources[host]
    meta['scope'] = {key: source.get(key) for key in ('site', 'query', 'mapping_sha256')}
    meta['snapshot_read_at'] = source.get('read_at')
    if value.get('complete') is not True:
        trail.gap(host, 'Host snapshot contains reported gaps.')
    meta['records'] = records = {record['id']: record for record in value['records']}
    if len(records) != len(value['records']):
        raise ValueError('Duplicate record identifiers.')
    if host == 'notion':
        for rid, record in records.items():
            h = record['host']
            trail.events.append(event(host, rid, h.get('updated'), h.get('last_edited_by'), 'modify',
                                      'last_edit', new=record.get('revision'), host_id=h.get('key', rid)))
        return
    meta['link_history_complete'] = source.get('link_history_complete')
    meta['content_fields'] = source.get('audit_content_ids', ['summary', 'description'])
    if source.get('with_events') is False or (source.get('with_events') is None and not value['events']):
        trail.gap(host, 'Jira event history is not available; use a snapshot made with --with-events.')
    seen = defaultdict(int)
    grouped = defaultdict(list)
    for item in value['events']:
        rid, kind, field = item['record'], item['kind'], item['field']
        record = records[rid]
        old, new = item.get('from'), item.get('to')
        if kind == 'status':
            groups = record['host'].get('audit_status_groups', {})
            approved = groups.get('approved', [])
            current = record.get('approval', {})
            steps = record['fields'].get('change_request', {}).get('approval_steps', {}).values()
            declared = any(x.get('on') == item['at'] and x.get('status') == new for x in (current, *steps))
            action = 'approve' if declared or (new in approved and old not in approved) else 'transition'
        elif kind == 'link':
            action = 'unlink' if old and not new else 'link'
        else:
            action = {'field': 'modify', 'comment': 'comment', 'comment_edit': 'comment_edit', 'create': 'create'}[kind]
        key = (rid, kind, field, item['host_id'])
        seen[key] += 1
        identifier = canonical([kind, field, item['host_id'], seen[key]]).decode()
        grouped[rid].append(event(host, rid, item.get('original_at', item.get('at')), item['actor'], action,
                                  field, old, new, host_id=identifier, zone_known='original_at' in item))
    for events in grouped.values():
        trail.events.extend(events)


def transport_recorder(trail, transport):
    def read(method, url, headers, body):
        status, response_headers, response = transport(method, url, headers, body)
        date_header = next((v for k, v in response_headers.items() if k.lower() == 'date'), None)
        if date_header:
            try:
                remote = parsedate_to_datetime(date_header)
                if remote.utcoffset() is not None:
                    trail.sources['jira']['host_times'].append({'host': remote.isoformat(),
                                                                'local': datetime.now(timezone.utc).isoformat()})
            except (TypeError, ValueError, OverflowError):
                pass
        if 200 <= status < 300:
            trail.retain('jira', response.encode() if isinstance(response, str) else response)
        return status, response_headers, response
    return read


def collect(options, *, runner=run_command, transport=None):
    trail = Trail()
    trail.selectors = {name: str(value) if name in {'github_pr', 'branch'} else str(Path(value).resolve())
                       for name in SOURCE_OPTIONS if (value := options.get(name))}

    def guarded(name, read):
        try:
            read()
        except SHAPE + (subprocess.TimeoutExpired,) as exc:
            if name not in trail.sources:
                trail.start(name)
            identifier = f' ({exc.code})' if isinstance(exc, HostError) else ''
            trail.gap(name, f'Source could not be fully read{identifier}.')

    if options.get('records'):
        guarded('records', lambda: record_files(trail, options['records'], options.get('roles')))
    if options.get('repo'):
        guarded('git', lambda: git_source(trail, options['repo'], options.get('records'), options.get('branch'), runner))
    if options.get('github_pr'):
        guarded('github', lambda: github_source(trail, options['github_pr'], runner))
    for host in ('jira', 'notion'):
        def read_snapshot():
            trail.start(host)
            path = Path(options[host + '_snapshot'])
            if path.is_dir():
                path /= 'snapshot.json'
            snapshot_source(trail, host, json.loads(trail.retain(host, path.read_bytes())))

        if options.get(host + '_snapshot'):
            guarded(host, read_snapshot)
        elif host == 'jira' and options.get('jira_mapping'):
            def read_jira():
                trail.start('jira')
                read = transport or urllib_transport
                # Xray authentication responses are credentials, not audit evidence.
                jira = Jira(transport_recorder(trail, read), xray_transport=read)
                mapping = prepare_mapping(load_mapping(options['jira_mapping']))
                value = jira.snapshot(mapping, with_events=True)
                trail.retain('jira-snapshot', value)
                snapshot_source(trail, 'jira', value)
            guarded('jira', read_jira)
    branch = trail.sources.get('git', {}).get('scope', {}).get('branch')
    if branch:
        trail.selectors['branch'] = branch
    return trail


GROUPS = ('attribution', 'time', 'approval', 'preservation', 'change-control', 'reasons',
          'exceptions', 'pull-requests', 'completeness')
DEFAULT_GENERIC = {'wip', 'fix', 'update', 'typo', 'misc'}


def time_of(e):
    value = stamp(e.get('at'))
    return value if value and value.tzinfo else None


def sort_event(e):
    return (e['source'], e['record'], e['at'] or '', canonical(e))


def actor_matches(actor, value):
    return bool(value) and value in (actor.get('id'), actor.get('name'))


def automation(e, configured):
    actor = e['actor']
    return actor['kind'] == 'automation' or any(actor_matches(actor, item) for item in configured)


def content_change(e, meta):
    action, field = e['action'], e['field']
    if e['source'] == 'jira':
        return action in {'create', 'delete', 'link', 'unlink'} or (action == 'modify' and
                                                                  field in meta.get('content_fields', []))
    return action in CHANGE and field not in {'approval', 'signed_by', 'status'}


def declared_date(value):
    try:
        return date.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def git_checks(trail, selected, report, tolerance, pattern, generic, now):
    meta = trail.sources.get('git', {})
    revision_started, editors, presence = {}, {}, set()
    for change in meta.get('changes', []):
        rid = change['record']
        before, after = change['before'] or {}, change['after'] or {}
        old_rev, new_rev = before.get('content_revision'), after.get('content_revision')
        author, authored, committed = change['author'], stamp(change['authored']), stamp(change['at'])
        context = event('git', rid, change['at'], author, 'modify' if after and before else
                        'create' if after else 'delete', host_id=change['sha'])

        def add(group, code, severity, detail, e=context):
            if group in selected:
                report.append(finding(code, severity, detail, e))

        if not before:
            revision_started[rid] = {}
            editors.pop(rid, None)
        if new_rev and new_rev != old_rev:
            revision_started.setdefault(rid, {})[new_rev] = committed
            editors[rid] = author
        if trail.roles and not any(actor_matches(author, member) for member in trail.roles):
            add('attribution', 'RDS902', 'info', 'Git author is not named in the supplied roles file.')
        if not authored or authored.utcoffset() is None:
            add('time', 'RDS903', 'review', 'Git author time or offset is unavailable.')
        elif authored > now:
            add('time', 'RDS904', 'review', 'Git author time is later than the report clock.')
        if before and after and new_rev != old_rev and isinstance(before.get('approval'), dict):
            add('approval', 'RDS908', 'hold', 'Content or links changed after a recorded approval.')
        if before.get('type') == 'tr' and after and (before.get('outcome') in {'pass', 'fail'} or
                isinstance(before.get('signed_by'), dict)):
            for field in ('outcome', 'revision', 'signed_by'):
                if before.get(field) != after.get(field):
                    add('preservation', 'RDS912', 'hold', 'Completed result changed under the same identity.',
                        dict(context, field=field))
        if before and not after and before.get('status') not in {'obsolete', 'superseded'}:
            add('preservation', 'RDS913', 'review', 'Record deleted without first being obsolete or superseded.')
        if after and after.get('status') == 'obsolete' and not after.get('obsoleted_by'):
            if rid not in presence:
                add('preservation', 'RDS914', 'review', 'Obsolete record does not identify a replacement.')
                presence.add(rid)
        else:
            presence.discard(rid)
        # Every commit changing a tracked record is in the caller's controlled scope.
        if pattern and not pattern.search(change['message']):
            add('change-control', 'RDS915', 'review', 'Commit touching a controlled record does not cite a CR.')
        message = change['message'].strip().casefold()
        if not message or message in generic:
            add('reasons', 'RDS917', 'review', 'Controlled record commit has no specific reason in its message.')
        for field in ('approval', 'signed_by'):
            old, block = before.get(field), after.get(field)
            if not isinstance(block, dict) or block == old:
                continue
            approval = event('git', rid, change['at'], block.get('by'), 'approve' if field == 'approval' else 'sign',
                             field, old, block, host_id=change['sha'])
            when = declared_date(block.get('on'))
            created = revision_started.get(rid, {}).get(block.get('revision'))
            if created is None and block.get('revision') == new_rev:
                created = committed
            if when and ((created and when < created.date()) or
                         (committed and when > committed.date() + timedelta(days=tolerance))):
                add('time', 'RDS907', 'review', 'Declared date falls outside the observed revision/recording dates.',
                    approval)
            elif when and created is None:
                add('time', 'RDS907', 'info', 'Earlier-date check is unassessable: the bound revision was not observed.',
                    approval)
            if field != 'approval':
                continue
            declared_author = after.get('authored_by')
            if (isinstance(old, dict) and old.get('revision') != block.get('revision') and block.get('revision') and
                    (not block.get('on') or block.get('on') == old.get('on') or actor_matches(author, declared_author)
                     or actor_matches(change['committer'], declared_author))):
                add('approval', 'RDS909', 'hold', 'Approval revision was rebound without a new date or by the author.',
                    approval)
            if block.get('by') and (block['by'] == declared_author or
                                   actor_matches(editors.get(rid, {}), block['by'])):
                add('approval', 'RDS910', 'review', 'Declared approver matches the author or last observed editor.',
                    approval)


def jira_checks(events, record, meta, add, reason_window):
    ordered = sorted((e for e in events if time_of(e)), key=time_of)
    groups = record.get('host', {}).get('audit_status_groups', {})
    editable = set(groups.get('draft', []) + groups.get('outdated', []) + groups.get('rejected', []))
    editable.update({'Draft', 'Outdated', 'Reopen', 'Reopened'})
    states = record.get('fields', {}).get('change_request', {}).get('approval_steps', {}).values()
    comments = [time_of(e) for e in ordered if e['action'] == 'comment' and e['new']]
    last_approval, editor = None, None
    for e in ordered:
        action, when = e['action'], time_of(e)
        if action == 'approve':
            if editor and time_of(editor) < when and actor_matches(editor['actor'], e['actor']['id']):
                add('approval', 'RDS910', 'review', 'Approving actor matches the last observed content editor.', e)
            if any(step.get('on') == e['at'] and step.get('by') == e['actor']['id'] and
                   step.get('actor_in_approvers') is False for step in states):
                add('approval', 'RDS911', 'review', 'Approving actor was not listed in the observed approvers field.', e)
            last_approval = e
        elif action == 'transition' and e['new'] in editable:
            last_approval = None
        elif content_change(e, meta) and action != 'create':
            editor = e
            if last_approval and time_of(last_approval) < when:
                add('approval', 'RDS908', 'hold', 'Content or links changed after a recorded approval.', e)
                add('change-control', 'RDS916', 'review', 'No transition to an editable status was observed before this edit.', e)
        if action == 'transition' and str(e['new']).casefold() in {'outdated', 'reopen', 'reopened'}:
            if not any(abs(when - comment) <= timedelta(minutes=reason_window) for comment in comments):
                add('reasons', 'RDS918', 'review', 'No comment was observed within the configured transition reason window.', e)


def github_checks(events, add, *, complete):
    ordered = sorted((e for e in events if time_of(e)), key=time_of)
    active = {}
    last_push = last_base = last_dismissal = None
    authors = {e['actor']['id'] for e in ordered if e['field'] == 'commit' and e['actor']['id']}
    for e in ordered:
        action, when = e['action'], time_of(e)
        if action == 'approve':
            if isinstance(e['host_id'], str):
                active[e['host_id'].removeprefix('review:')] = e
        elif action == 'review_dismissed':
            if active.pop(e['new'], None):
                last_dismissal = e
        elif action in {'force_push', 'base_change'} and any(time_of(r) < when for r in active.values()):
            if action == 'force_push':
                last_push = e
            else:
                last_base = e
        elif action == 'merge':
            latest = max((time_of(r) for r in active.values()), default=None)
            if last_push and time_of(last_push) < when and (not latest or latest <= time_of(last_push)):
                add('pull-requests', 'RDS922', 'hold', 'Force push followed approval without an observed later approval before merge.', last_push)
            if last_dismissal and time_of(last_dismissal) < when and (not latest or latest <= time_of(last_dismissal)):
                add('pull-requests', 'RDS923', 'hold', 'An approving review was dismissed without observed re-approval before merge.', e)
            approvers = {r['actor']['id'] for r in active.values()}
            if complete and len(approvers) == 1 and e['actor']['id'] in approvers & authors:
                add('pull-requests', 'RDS925', 'review', 'Merge actor was the sole observed approver and a commit author.', e)
    if last_base:
        add('pull-requests', 'RDS924', 'review', 'The PR base changed after approval.', last_base)
    if last_push and not any(e['action'] == 'merge' for e in ordered):
        latest = max((time_of(r) for r in active.values()), default=None)
        if not latest or latest <= time_of(last_push):
            add('pull-requests', 'RDS922', 'review', 'The head was force-pushed after approval; no later approval was observed.', last_push)


def exceptions(events, meta, add, hours, zone):
    toggles = defaultdict(list)
    edits = []
    for e in sorted((x for x in events if time_of(x)), key=time_of):
        when = time_of(e)
        if e['action'] in {'transition', 'modify', 'link', 'unlink'} and e['field'] and e['new'] != e['old']:
            if hours and not hours[0] <= when.astimezone(zone).hour < hours[1]:
                add('exceptions', 'RDS920', 'info', 'Change took place outside the configured working hours.', e)
            previous = toggles[e['field']]
            previous.append(e)
            if len(previous) >= 3:
                a, b, c = previous[-3:]
                if (when - time_of(a) <= timedelta(hours=24) and a['old'] == b['new'] == c['old'] and
                        a['new'] == b['old'] == c['new']):
                    add('exceptions', 'RDS919', 'review', 'A field toggled at least three times in 24 hours.', e)
        if content_change(e, meta) and e['action'] != 'create':
            edits.append(e)
        release = e['action'] == 'transition' and str(e['new']).casefold() in {'release', 'released'}
        if e['action'] in {'approve', 'merge'} or release:
            recent = {x['host_id'] or id(x) for x in edits if timedelta(0) < when - time_of(x) <= timedelta(minutes=15)}
            if len(recent) >= 3:
                add('exceptions', 'RDS921', 'review', 'At least three edit events immediately preceded approval or release.', e)


def check(trail, *, checks=None, working_hours=None, tz=None, declared_date_tolerance=7,
          reason_window=30, automation_actors=(), cr_pattern=None, generic_reasons=None):
    selected = set(checks.split(',') if checks is not None else set(GROUPS) - {'exceptions'})
    selected = {name.strip() for name in selected}
    if not selected or selected - set(GROUPS):
        raise ValueError('Unknown check group. Use ' + ', '.join(GROUPS) + '.')
    if not 0 <= declared_date_tolerance <= 365000 or not 0 <= reason_window <= 525600:
        raise ValueError('Review windows must be non-negative and within supported bounds.')
    pattern = re.compile(cr_pattern) if cr_pattern else None
    generic = DEFAULT_GENERIC if generic_reasons is None else {str(x).strip().casefold() for x in generic_reasons}
    hours, zone = None, None
    if working_hours or tz:
        if not (working_hours and tz and re.fullmatch(r'\d{2}-\d{2}', working_hours)):
            raise ValueError('Use --working-hours HH-HH with --tz ZONE.')
        hours = tuple(map(int, working_hours.split('-')))
        if not 0 <= hours[0] < hours[1] <= 24:
            raise ValueError('Working hours must be an increasing interval from 00 to 24.')
        try:
            zone = ZoneInfo(tz)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError('Unknown time zone or zone database unavailable; install IANA zone data.') from None
        selected.add('exceptions')
    now = stamp(trail.read_at)
    report, grouped, history = [], defaultdict(list), defaultdict(list)

    def add(group, code, severity, detail, e=None, **target):
        if group in selected:
            report.append(finding(code, severity, detail, e, **target))

    for e in trail.events:
        source, rid = e['source'], e['record']
        grouped[source, rid].append(e)
        if source == 'notion':
            continue
        who = e['actor']
        meta = trail.sources.get(source, {})
        if not (who['id'] or who['name']):
            add('attribution', 'RDS900', 'review', 'No actor was recorded.', e)
        if source in {'git', 'jira'} and content_change(e, meta) and automation(e, automation_actors):
            add('attribution', 'RDS901', 'review', 'An automation actor changed a controlled record.', e)
        when = time_of(e)
        if when is None or not e['at_zone']:
            add('time', 'RDS903', 'review', 'Event time or original offset is unavailable.', e)
        if when and when > now:
            add('time', 'RDS904', 'review', 'Event time is later than the report clock.', e)
        if when and source != 'github':
            history[source, rid].append(e)
    for e in sequence_breaks(history) if not trail.sequence else trail.sequence:
        add('time', 'RDS905', 'review', 'Event time went backwards in the observed source sequence.', e)
    git_checks(trail, selected, report, declared_date_tolerance, pattern, generic, now)
    for source, meta in trail.sources.items():
        for gap in meta['gaps']:
            add('completeness', 'RDS926', 'review', gap, source=source)
        if source == 'notion':
            for group in GROUPS:
                if group in selected:
                    report.append(finding('RDS928', 'info', f'{group}: Notion history is unassessable (last edit only).', source=source))
            continue
        if source == 'jira' and meta.get('link_history_complete') is not True:
            add('completeness', 'RDS929', 'info', 'Jira link-change coverage is not established.', source=source)
        if any(abs(stamp(pair['host']) - stamp(pair['local'])) > timedelta(minutes=5) for pair in meta['host_times']):
            add('time', 'RDS906', 'review', 'Observed HTTP Date differs from the local read clock by more than five minutes.', source=source)
        for rid, record in meta['records'].items():
            if source == 'records' and record.get('status') == 'obsolete' and not record.get('obsoleted_by'):
                add('preservation', 'RDS914', 'review', 'Obsolete record does not identify a replacement.', source=source, record=rid)
            has_history = grouped.get(('git' if source == 'records' else source, rid))
            if not has_history:
                add('completeness', 'RDS927', 'info', 'No history event was observed for this record.', source=source, record=rid)
    for (source, rid), events in grouped.items():
        meta = trail.sources.get(source, {})
        if source == 'jira':
            jira_checks(events, meta['records'].get(rid, {}), meta, add, reason_window)
        elif source == 'github':
            github_checks(events, add, complete=meta.get('complete', False))
        if source != 'notion' and 'exceptions' in selected:
            exceptions(events, meta, add, hours, zone)
    return {'checks': [name for name in GROUPS if name in selected], 'findings': sorted(report, key=canonical),
            'complete': bool(trail.sources) and all(meta['complete'] for meta in trail.sources.values()),
            'limitations': list(LIMITATIONS)}


def sequence_breaks(groups):
    return [current for events in groups.values() for prior, current in zip(events, events[1:])
            if time_of(prior) > time_of(current)]


MANIFEST = 'MANIFEST.sha256'
REQUIRED_FILES = {'bundle.json', 'events.jsonl'}
EVENT_KEYS = {'source', 'record', 'at', 'at_zone', 'actor', 'action', 'field', 'old', 'new', 'reason', 'host_id'}
CSV_FIELDS = ('code', 'severity', 'source', 'record', 'at', 'actor', 'action', 'field', 'detail')
HEX = r'[0-9a-f]{64}'
RAW_FILE = r'raw/[a-z][a-z-]*-[0-9]{6,}'


class BundleError(ValueError):
    def __init__(self, path, detail):
        super().__init__(detail)
        self.path = str(path)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def capture(trail, out, *, previous=None):
    root = Path(out)
    link = None
    if previous is not None:
        prior = Path(previous)
        if prior.parent.resolve() != root.parent.resolve():
            raise ValueError('Previous bundle must be a sibling directory.')
        digest, _meta, _events = read_bundle(prior)
        link = {'digest': digest, 'directory': prior.name}
    groups = defaultdict(list)
    for e in trail.events:
        if e['source'] not in {'github', 'notion', 'records'} and time_of(e):
            groups[e['source'], e['record']].append(e)
    report = check(trail)
    metadata = dict(format=FORMAT, tool_version=VERSION, read_at=trail.read_at, sources=trail.sources,
                    selectors=trail.selectors, roles=trail.roles, previous=link,
                    sequence=sequence_breaks(groups) + trail.sequence, report=report,
                    complete=report['complete'])
    members = {'bundle.json': canonical(metadata) + b'\n',
               'events.jsonl': b''.join(canonical(e) + b'\n' for e in sorted(trail.events, key=sort_event))}
    members.update({'raw/' + key: blob for key, blob in trail.raw.items()})
    root.mkdir(mode=0o700)
    (root / 'raw').mkdir(mode=0o700)
    for name, blob in members.items():
        (root / name).write_bytes(blob)
    manifest = ''.join(f'{sha(members[name])}  {name}\n' for name in sorted(members)).encode('ascii')
    (root / MANIFEST).write_bytes(manifest)
    return sha(manifest)


def read_bundle(directory):
    root = Path(directory)

    def regular(name):
        path = root / name
        if path.is_symlink() or not path.is_file():
            raise BundleError(name, 'Missing or non-regular bundle member.')
        try:
            return path.read_bytes()
        except OSError:
            raise BundleError(name, 'Could not read bundle member.') from None

    if root.is_symlink() or not root.is_dir():
        raise BundleError(root.name, 'Missing or non-regular bundle directory.')
    manifest = regular(MANIFEST)
    if not manifest.endswith(b'\n'):
        raise BundleError(MANIFEST, 'Manifest has no final newline.')
    members = {}
    for line in manifest.splitlines():
        match = re.fullmatch(rb'([0-9a-f]{64})  ([a-z0-9./-]+)', line)
        if not match:
            raise BundleError(MANIFEST, 'Malformed manifest line.')
        want, name = (part.decode('ascii') for part in match.groups())
        if name in members or (name not in REQUIRED_FILES and not re.fullmatch(RAW_FILE, name)):
            raise BundleError(MANIFEST, 'Duplicate or invalid member name.')
        if name.startswith('raw/') and (root / 'raw').is_symlink():
            raise BundleError('raw', 'Raw directory is a symbolic link.')
        data = regular(name)
        if sha(data) != want:
            raise BundleError(name, 'File digest differs from its manifest entry.')
        members[name] = data if name in REQUIRED_FILES else b''
    for name in sorted(REQUIRED_FILES - members.keys()):
        raise BundleError(name, 'Required member is not in the manifest.')
    raw_dir = root / 'raw'
    if raw_dir.is_symlink() or not raw_dir.is_dir():
        raise BundleError('raw', 'Missing or non-regular raw directory.')
    actual = {p.name for p in root.iterdir()} - {MANIFEST, 'raw'}
    actual.update('raw/' + p.name for p in raw_dir.iterdir())
    if actual - members.keys():
        raise BundleError(min(actual - members.keys()), 'Unlisted bundle member.')
    try:
        meta = json.loads(members['bundle.json'])
        if (meta['format'] != FORMAT or not isinstance(meta['sources'], dict) or
                time_of({'at': meta['read_at']}) is None or not isinstance(meta['report']['findings'], list) or
                not isinstance(meta['roles'], list) or not isinstance(meta['sequence'], list) or
                not (meta['previous'] is None or isinstance(meta['previous'], dict))):
            raise ValueError('Unsupported bundle format.')
    except (TypeError, ValueError, KeyError):
        raise BundleError('bundle.json', 'Invalid or unsupported bundle metadata.') from None
    try:
        events = [json.loads(line) for line in members['events.jsonl'].splitlines()]
        if any(not event_shape(e) or e['action'] not in ACTIONS for e in events) or events != sorted(events, key=sort_event):
            raise ValueError('Unexpected event format or order.')
        if members['events.jsonl'] != b''.join(canonical(e) + b'\n' for e in events):
            raise ValueError('Non-canonical events.')
    except (TypeError, ValueError, KeyError):
        raise BundleError('events.jsonl', 'Invalid or non-canonical events.') from None
    return sha(manifest), meta, events


def live_findings(meta, captured, live):
    # Compare stable host identities, not positions or current values.
    def indexed(events):
        result = defaultdict(list)
        for e in events:
            result[e['record'], e['host_id'], e['field']].append(e)
        return result

    report = []
    for source, before in sorted(meta['sources'].items()):
        after = live.sources.get(source)
        if after is None or before['scope'] != after['scope']:
            report.append(finding('RDS935', 'review', 'Captured source scope was not read again; comparison is unassessable.', source=source))
            continue
        if not before['complete'] or not after['complete']:
            report.append(finding('RDS935', 'review', 'Comparison is partial; absence cannot be established from an incomplete read.', source=source))
        known = indexed(e for e in captured if e['source'] == source and
                        (not time_of(e) or time_of(e) <= stamp(live.read_at)))
        current = indexed(e for e in live.events if e['source'] == source)
        for key, old in known.items():
            new = current.get(key, [])
            if not new:
                if after['complete']:
                    report.append(finding('RDS932', 'review', f'Captured event not observed now ({key[1]}).', old[0]))
            elif any(canonical(e) not in {canonical(x) for x in new} for e in old):
                report.append(finding('RDS933', 'review', f'Captured event values differ now ({key[1]}).', old[0]))
        if source == 'git' and after['complete']:
            for commit in sorted(set(before.get('commits', [])) - set(after.get('commits', []))):
                report.append(finding('RDS934', 'hold', f'Commit {commit} is no longer reachable from the captured branch.',
                                      source=source, record=before['scope']['branch']))
    return report


def verification(findings, **values):
    return {'ok': not findings, 'findings': findings, 'limitations': list(LIMITATIONS), **values}


def verify(directory, *, chain=False, live=None):
    root = Path(directory)
    try:
        digest, meta, events = read_bundle(root)
    except BundleError as error:
        return verification([finding('RDS930', 'hold', str(error), source='bundle', record=error.path)])
    count = 1
    if chain:
        link, seen = meta['previous'], {root.name}
        while link is not None:
            try:
                name, expected = link['directory'], link['digest']
                if (not isinstance(name, str) or Path(name).name != name or name in {'', '.', '..'} | seen or
                        not isinstance(expected, str) or not re.fullmatch(HEX, expected)):
                    raise ValueError('Invalid or cyclic previous link.')
                preceding, prior, _ = read_bundle(root.parent / name)
                if expected != preceding:
                    raise ValueError('Previous manifest digest differs from the link.')
                seen.add(name)
                link = prior['previous']
                count += 1
            except (TypeError, KeyError, ValueError, OSError) as exc:
                location = ': ' + exc.path if isinstance(exc, BundleError) else ''
                return verification([finding('RDS931', 'hold', f'Broken previous link{location}. {exc}',
                                             source='bundle', record=str(link))], digest=digest, chain=count)
    result = live_findings(meta, events, live) if live is not None else []
    return verification(result, digest=digest, chain=count)


def event_shape(e):
    return (isinstance(e, dict) and EVENT_KEYS <= e.keys() and
            all(isinstance(e[key], str) and e[key].strip() for key in ('source', 'record', 'action')) and
            all(e[key] is None or isinstance(e[key], str) for key in ('at', 'at_zone', 'field', 'reason', 'host_id')) and
            isinstance(e['actor'], dict) and {'id', 'name', 'kind'} <= e['actor'].keys() and
            e['actor']['kind'] in ('human', 'automation', 'unknown') and
            all(e['actor'][key] is None or isinstance(e['actor'][key], str) for key in ('id', 'name')))


def review_events(events, record):
    report = []
    prior = None
    if not isinstance(events, list) or not events:
        return verification([finding('RDS936', 'review', 'Supply a non-empty event list.', record=record)])
    for index, e in enumerate(events, 1):
        if not event_shape(e):
            report.append(finding('RDS936', 'review', f'Event {index} lacks required keys or valid field types.', record=record))
            continue
        if e['record'] != record:
            report.append(finding('RDS937', 'review', f'Event {index} belongs to a different object.', e))
        if e['action'] not in ACTIONS:
            report.append(finding('RDS938', 'review', f'Event {index} uses an unknown action.', e))
        when = time_of(e)
        if when is None or when.utcoffset() != timedelta(0) or not e['at_zone'] or not re.fullmatch(r'[+-]\d{2}:\d{2}', e['at_zone']):
            report.append(finding('RDS903', 'review', f'Event {index} has no valid UTC time or original offset.', e))
        elif e['record'] == record:
            if prior and when < prior:
                report.append(finding('RDS905', 'review', f'Event {index} goes backwards in time.', e))
            prior = when
    return verification(report)


def review_record(bundle, out):
    from html import escape

    digest, meta, _ = read_bundle(bundle)
    report = meta['report']
    lines = ['# Audit trail review', '', f'Bundle digest: `{digest}`', '',
             f"Checks run: {', '.join(report['checks'])}", '',
             'Captured reads marked complete: ' + ('yes' if meta['complete'] else 'no'), '',
             'Reviewer name: ', 'Reviewer role: ', 'Reviewer date: ', '', '## Findings', '']
    for item in report['findings']:
        target = ' / '.join(str(item[key]) for key in ('source', 'record', 'at', 'action', 'field') if item[key])
        lines.extend([f"- {item['code']} ({item['severity']}): {escape(target)}. {escape(item['detail'])}",
                      '  - Disposition: ', '  - Rationale: ', ''])
    if not report['findings']:
        lines.extend(['No review items were reported.', ''])
    lines.extend(['## Limitations', '', *('- ' + item for item in LIMITATIONS), ''])
    with Path(out).open('x', encoding='utf-8') as output:
        output.write('\n'.join(lines))


def check_bundle(directory, **options):
    _digest, meta, events = read_bundle(directory)
    trail = Trail()
    trail.sources, trail.read_at, trail.roles = meta['sources'], meta['read_at'], meta['roles']
    trail.events, trail.sequence = events, meta['sequence']
    return check(trail, **options)


def safe_cell(value):
    # Spreadsheets treat a leading =, +, -, @, tab or line break (after spaces) as a formula.
    text = '' if value is None else str(value)
    return "'" + text if text.lstrip(' ').startswith(('=', '+', '-', '@', '\t', '\r', '\n')) else text


def write_csv(report, path):
    with Path(path).open('x', newline='', encoding='utf-8') as output:
        writer = csv.DictWriter(output, CSV_FIELDS)
        writer.writeheader()
        writer.writerows({key: safe_cell(row.get(key)) for key in CSV_FIELDS} for row in report['findings'])


def add_sources(parser):
    for name in SOURCE_OPTIONS:
        parser.add_argument('--' + name.replace('_', '-'))


def source_args(parser, args):
    options = {name: getattr(args, name) for name in SOURCE_OPTIONS if getattr(args, name)}
    if 'jira_snapshot' in options and 'jira_mapping' in options:
        parser.error('Choose one of --jira-snapshot or --jira-mapping.')
    if 'branch' in options and 'repo' not in options:
        parser.error('--branch requires --repo.')
    if 'roles' in options and 'records' not in options:
        parser.error('--roles requires --records.')
    return options


def list_file(path):
    values = json.loads(Path(path).read_bytes()) if path else []
    if not isinstance(values, list) or not all(isinstance(item, str) and item.strip() for item in values):
        raise ValueError('Expected a JSON array of non-empty strings.')
    return values


def output_report(report, as_json):
    if as_json:
        print(json.dumps(report, ensure_ascii=False))
        return
    print('Checks: ' + ', '.join(report['checks']))
    print('Requested reads complete: ' + ('yes' if report['complete'] else 'no'))
    for f in report['findings']:
        target = '/'.join(filter(None, (f['source'], f['record'])))
        text_level = {'hold': 'warning', 'review': 'warning', 'info': 'info'}[f['severity']]
        print(f"{text_level} {f['code']} {target}: [{f['severity']}] {f['detail']}")
    for text in report['limitations']:
        print(text)


def main(argv=None, *, runner=run_command, transport=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    checking = commands.add_parser('check')
    add_sources(checking)
    checking.add_argument('--bundle')
    checking.add_argument('--checks')
    checking.add_argument('--working-hours')
    checking.add_argument('--tz')
    checking.add_argument('--declared-date-tolerance', type=int, default=7)
    checking.add_argument('--reason-window', type=int, default=30)
    checking.add_argument('--automation-actors')
    checking.add_argument('--cr-pattern')
    checking.add_argument('--generic-reasons')
    checking.add_argument('--json', action='store_true')
    checking.add_argument('--csv')
    capturing = commands.add_parser('capture')
    add_sources(capturing)
    capturing.add_argument('--out', required=True)
    capturing.add_argument('--previous')
    verifying = commands.add_parser('verify')
    add_sources(verifying)
    verifying.add_argument('directory')
    mode = verifying.add_mutually_exclusive_group()
    mode.add_argument('--chain', action='store_true')
    mode.add_argument('--against-live', action='store_true')
    reviewing = commands.add_parser('review-events')
    reviewing.add_argument('file')
    reviewing.add_argument('--object', required=True)
    record = commands.add_parser('review-record')
    record.add_argument('--bundle', required=True)
    record.add_argument('--out', required=True)
    args = parser.parse_args(argv)

    def collect_sources(options):
        return collect(options, runner=runner, transport=transport)

    try:
        if args.command == 'check':
            sources = source_args(parser, args)
            if bool(args.bundle) == bool(sources):
                parser.error('Supply sources or --bundle, not both.')
            options = dict(checks=args.checks, working_hours=args.working_hours, tz=args.tz,
                           declared_date_tolerance=args.declared_date_tolerance, reason_window=args.reason_window,
                           automation_actors=list_file(args.automation_actors), cr_pattern=args.cr_pattern,
                           generic_reasons=list_file(args.generic_reasons) if args.generic_reasons else None)
            report = check_bundle(args.bundle, **options) if args.bundle else check(collect_sources(sources), **options)
            if args.csv:
                write_csv(report, args.csv)
            output_report(report, args.json)
            return 0 if report['complete'] else 2
        if args.command == 'capture':
            sources = source_args(parser, args)
            if not sources:
                parser.error('Supply at least one source.')
            trail = collect_sources(sources)
            digest = capture(trail, args.out, previous=args.previous)
            complete = all(meta['complete'] for meta in trail.sources.values())
            print(json.dumps(dict(digest=digest, complete=complete, limitations=LIMITATIONS)))
            return 0 if complete else 2
        if args.command == 'verify':
            sources = source_args(parser, args)
            if sources and not args.against_live:
                parser.error('Source arguments require --against-live.')
            result = verify(args.directory, chain=args.chain)
            if args.against_live and result['ok']:
                _, meta, _ = read_bundle(args.directory)
                if not sources:
                    sources = meta.get('selectors', {})
                result = verify(args.directory, live=collect_sources(sources))
        elif args.command == 'review-events':
            data = Path(args.file).read_bytes()
            try:
                events = json.loads(data)
                if isinstance(events, dict):
                    events = [events]
            except json.JSONDecodeError:
                events = list(json_stream(data))
            result = review_events(events, args.object)
        else:
            review_record(args.bundle, args.out)
            return 0
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result['ok'] else 1
    except (ValueError, OSError, re.error, OverflowError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    sys.exit(main())
