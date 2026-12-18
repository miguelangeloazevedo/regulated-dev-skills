"""Read Jira Cloud issue configuration, records and workflow history."""
import argparse
import base64
from collections import defaultdict
import json
import os
import re
from urllib.parse import quote, urlencode

from rds_hosts import (BAD_SHAPE, Client, Findings, HostError, array, canonical,
                       cli_error, comment_preview, credential, cursor_pages,
                       expand_mapping, load_mapping, normal_record, offset_pages,
                       print_gaps, revision, snapshot, text, utc, write_snapshot)
from rds_drafts import CEILING as DRAFT_CEILING, draft_values, verify_draft
from rds_register import actors, check_rows, register_arguments, register_mapping, register_output, scalar
from rds_xray import Xray
from validate import LINKS, OUTCOMES, TYPES

API = '/rest/api/3'
PROJECT = r'[A-Z][A-Z0-9_]*'
ISSUE = PROJECT + r'-[1-9][0-9]*'
SITE = r'https://[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.atlassian\.net'
LINK_KINDS = set(LINKS) | {'affects', 'evidence', 'test_target', 'external'}


def strings(items):
    return [text(item) for item in array(items)]


def check_statuses(groups):
    used = set()
    for normal, names in groups.items():
        text(normal)
        names = strings(names)
        if used.intersection(names):
            raise ValueError('Ambiguous status')
        used.update(names)


def prepare_mapping(mapping, *, discover=False):
    mapping = expand_mapping(mapping, 'jira')
    try:
        projects = strings(mapping['projects'])
        if not projects or len(set(projects)) != len(projects) or not all(re.fullmatch(PROJECT, p) for p in projects):
            raise ValueError('Invalid project list')
        if 'jql' not in mapping or mapping['jql'] is None:
            mapping['jql'] = 'project in (' + ', '.join(projects) + ') ORDER BY key'
        text(mapping['jql'])
        if discover:
            return mapping
        if not mapping.get('work_types'):
            raise ValueError('No work types')
        for kind, names in mapping['work_types'].items():
            if kind not in set(TYPES) | {'req', 'requirement'} or not strings(names):
                raise ValueError('Invalid work type alias')
        strings(mapping.get('ignored_work_types', []))
        strings(mapping.get('content_fields', []))
        if 'test_results' in mapping:
            check_test_results(mapping['test_results'])
        level = mapping.get('requirement_level')
        if level:
            text(level['field'])
            if not set(level['map'].values()) | {level.get('default', 'req')} <= {'sys', 'sw', 'req'}:
                raise ValueError('Invalid requirement level')
        for role, rule in mapping.get('roles', {}).items():
            text(role)
            text(rule['field'])
            text(rule['contains'])
        check_statuses(mapping.get('statuses', {}))
        for groups in mapping.get('status_overrides', {}).values():
            check_statuses(groups)
        names = set()
        for rule in array(mapping.get('links', [])):
            name = text(rule['type'])
            if name in names or rule['stored_on'] not in ('outward', 'inward') or rule['as'] not in LINK_KINDS:
                raise ValueError('Invalid link mapping')
            names.add(name)
            text(rule['outward'])
            text(rule['inward'])
            if rule['as'] == 'external':
                text(rule['external_kind'])
            if 'external_kind' in rule:
                text(rule['external_kind'])
            if 'role' in rule:
                text(rule['role'])
        cr = mapping.get('change_request')
        if cr:
            if cr['work_type'] not in mapping['work_types'].get('cr', []):
                raise ValueError('CR does not match mapped work type')
            strings(cr['approved'])
            strings(cr['authorised'])
            if not set(strings(cr['scope_links'])) <= names:
                raise ValueError('Scope link is missing')
            steps = set()
            for step in array(cr['approval_steps']):
                name = text(step['name'])
                if name in steps:
                    raise ValueError('Duplicate approval step')
                steps.add(name)
                text(step['from'])
                text(step['to'])
                if 'approvers_field' in step:
                    text(step['approvers_field'])
            if not {'request', 'proposal'} <= steps:
                raise ValueError('Missing request or proposal step')
        workflow = mapping.get('approval', {})
        strings(workflow.get('transitions', []))
        if 'approvers_field' in workflow:
            text(workflow['approvers_field'])
        return mapping
    except BAD_SHAPE:
        raise HostError('RDS702', 'Invalid Jira mapping; check projects, aliases, fields, links and statuses.') from None


def check_test_results(rule):
    try:
        source = rule['source']
        keys = {'source', 'map'}
        if source == 'field':
            keys.add('field')
            if not text(rule['field']).strip():
                raise ValueError('Empty field name')
        elif source != 'xray-cloud':
            raise ValueError('Invalid test results source')
        if set(rule) != keys or not rule['map']:
            raise ValueError('Invalid test results mapping')
        for host, outcome in rule['map'].items():
            if not text(host).strip() or outcome not in OUTCOMES:
                raise ValueError('Invalid test outcome')
    except BAD_SHAPE:
        raise HostError('RDS702', 'Invalid Jira test_results mapping; check source, field and outcome map.') from None


def set_outcome(record, source, value, outcomes, findings, *, final=True):
    outcome = outcomes.get(value) if isinstance(value, str) else None
    if not final:
        findings.add('RDS714', record['id'], 'Xray run status is not final.')
        outcome = None
    elif source == 'jira-field' and (not value or isinstance(value, str) and not value.strip()):
        findings.add('RDS712', record['id'], 'Jira result field is empty.')
    elif outcome is None:
        findings.add('RDS713', record['id'], 'Host test outcome is not mapped.')
    record['fields'].update(outcome=outcome or 'unknown', outcome_source=source, host_outcome=value)


def validate_issue_key(value):
    if not isinstance(value, str) or not re.fullmatch(ISSUE, value):
        raise ValueError('Invalid Jira key')
    return value


def plain(value):
    if isinstance(value, dict):
        return value.get('value', value.get('name'))
    return value


def status_groups(mapping, record_type):
    overrides = mapping.get('status_overrides', {})
    return {**mapping.get('statuses', {}), **overrides.get(record_type, {})}


def jira_cursor(page, *, bulk=False):
    token = page.get('nextPageToken')
    last = page.get('isLast')
    if last is True and not token:
        return False, None
    if last is None and token is None and bulk:
        return False, None
    if last is True or (last is not None and last is not False):
        raise ValueError('Invalid isLast')
    return True, token


def actor(user):
    result = {'id': user.get('accountId'), 'name': user.get('displayName')}
    if user.get('accountType') in ('app', 'atlassian', 'customer'):
        result['type'] = user['accountType']
    return result


class Jira:
    def __init__(self, transport=None, *, xray_transport=None):
        self.xray_transport = transport if xray_transport is None else xray_transport
        self.site = credential('RDS_JIRA_SITE')
        if not re.fullmatch(SITE, self.site):
            raise HostError('RDS709', 'RDS_JIRA_SITE')
        bearer = os.environ.get('RDS_JIRA_BEARER')
        if bearer:
            cloud = credential('RDS_JIRA_CLOUD_ID')
            if not re.fullmatch(r'[A-Za-z0-9_-]+', cloud):
                raise HostError('RDS709', 'RDS_JIRA_CLOUD_ID')
            base = 'https://api.atlassian.com/ex/jira/' + cloud
            auth = 'Bearer ' + bearer
        else:
            base = self.site
            pair = credential('RDS_JIRA_EMAIL') + ':' + credential('RDS_JIRA_API_TOKEN')
            auth = 'Basic ' + base64.b64encode(pair.encode('utf-8')).decode('ascii')
        self.client = Client(base, {'Authorization': auth}, transport)

    def discover(self, projects, findings=None):
        findings = findings if findings is not None else Findings()

        def get(obj, path, unpack):
            try:
                return unpack(self.client.request('GET', API + path))
            except HostError as error:
                findings.failed(obj, error)
            except BAD_SHAPE:
                findings.malformed(obj)
            return None

        def fields(data):
            return [{'id': text(x['id']), 'name': text(x['name'])} for x in array(data)]

        def links(data):
            return [{k: text(x[k]) for k in ('id', 'name', 'outward', 'inward')}
                    for x in array(data['issueLinkTypes'])]

        def workflows(data):
            return [dict(id=text(x['id']), name=text(x['name']), statuses=fields(x['statuses'])) for x in array(data)]

        return {'site': self.site, 'fields': get('fields', '/field', fields),
                'link_types': get('link types', '/issueLinkType', links),
                'projects': {key: get(key, '/project/' + key + '/statuses', workflows) for key in projects},
                'complete': findings.complete, 'gaps': findings.gaps}

    def _resolve(self, mapping, findings):
        config = self.discover(mapping['projects'], findings)
        types, fields, links, status_names = {}, {}, {}, {}
        aliases = mapping['work_types']
        ignored = mapping.get('ignored_work_types', [])
        cr = mapping.get('change_request', {})
        for project, workflows in config['projects'].items():
            types[project], status_names[project] = {}, {}
            if workflows is None:
                continue
            for kind, names in aliases.items():
                matches = [w for w in workflows if w['name'] in names]
                if not matches:
                    findings.add('RDS703', project, f'No work type matches {names!r}.')
                for w in matches:
                    obj = project + '/' + w['name']
                    if w['id'] in types[project] or w['name'] in ignored:
                        findings.add('RDS703', obj, 'Work type matches conflicting mapping entries.')
                        types[project][w['id']] = None
                        continue
                    types[project][w['id']] = kind
                    present = {s['name'] for s in w['statuses']}
                    status_names[project][w['id']] = present
                    required = {name for names in status_groups(mapping, kind).values() for name in names}
                    if kind == 'cr' and cr:
                        required.update(cr['approved'] + cr['authorised'])
                        required.update(step[k] for step in cr['approval_steps'] for k in ('from', 'to'))
                    for name in sorted(required - present):
                        findings.add('RDS703', obj, f'Status {name!r} is missing from this workflow.')
            for w in workflows:
                if w['name'] in ignored and w['id'] not in types[project]:
                    types[project][w['id']] = 'ignore'
        if config['link_types'] is not None:
            for rule in mapping.get('links', []):
                matches = [item for item in config['link_types'] if item['name'] == rule['type']]
                if len(matches) != 1 or any(matches[0][k] != rule[k] for k in ('outward', 'inward')):
                    findings.add('RDS703', rule['type'], 'Link type name or direction text does not match.')
                else:
                    links[matches[0]['id']] = rule
        if config['fields'] is not None:
            required = set(mapping.get('content_fields', []))
            results = mapping.get('test_results', {})
            if results.get('source') == 'field':
                required.add(results['field'])
            if mapping.get('requirement_level'):
                required.add(mapping['requirement_level']['field'])
            required.update(rule['field'] for rule in mapping.get('roles', {}).values())
            if mapping.get('approval', {}).get('approvers_field'):
                required.add(mapping['approval']['approvers_field'])
            optional = {s['approvers_field'] for s in cr.get('approval_steps', []) if s.get('approvers_field')}
            for name in sorted(required | optional):
                exact = [f for f in config['fields'] if f['id'] == name]
                matches = exact or [f for f in config['fields'] if f['name'] == name]
                if len(matches) > 1:
                    findings.add('RDS704', name, 'Ambiguous field name; use the field id.')
                elif not matches:
                    warning = name in optional and name not in required
                    findings.add('RDS705' if warning else 'RDS703', name, 'Mapped field is missing.',
                                 severity='warning' if warning else 'error')
                else:
                    fields[name] = matches[0]['id']
        return {'types': types, 'status_names': status_names, 'fields': fields, 'links': links}

    def check_mapping(self, mapping):
        findings = Findings()
        resolved = self._resolve(mapping, findings)
        for item in self.search(mapping, resolved, findings):
            key = 'search'
            try:
                key = validate_issue_key(item['key'])
                project = text(item['fields']['project']['key'])
                work_type = text(item['fields']['issuetype']['id'])
                if key.rsplit('-', 1)[0] != project or not resolved['types'].get(project, {}).get(work_type):
                    raise ValueError('Unmapped type or project')
            except BAD_SHAPE:
                findings.add('RDS707', key, 'Issue has an unmapped work type or is outside configured projects.')
        if mapping.get('test_results', {}).get('source') == 'xray-cloud':
            try:
                Xray(self.xray_transport).check()
            except HostError as error:
                findings.failed('Xray mapping check', error)
            except BAD_SHAPE:
                findings.malformed('Xray mapping check')
        return resolved, findings.gaps

    def search(self, mapping, resolved, findings):
        fields = {'summary', 'status', 'issuetype', 'project', 'issuelinks', 'updated', 'created', 'creator'}
        fields.update(resolved['fields'].values())

        def fetch(token):
            body = {'jql': mapping['jql'], 'fields': sorted(fields), 'maxResults': 100}
            if token is not None:
                body['nextPageToken'] = token
            return self.client.request('POST', API + '/search/jql', body)

        return cursor_pages(fetch, 'issues', jira_cursor, findings, 'search')

    def histories(self, issues, findings):
        """Return issue histories and the keys for which the read was incomplete."""
        results = defaultdict(list)
        incomplete = set()
        by_id = {i['id']: key for key, i in issues.items()}
        keys = sorted(issues)
        fallback = False
        for index in range(0, len(keys), 1000):
            batch = keys[index:index + 1000]
            ids = {issues[k]['id'] for k in batch}
            if not fallback:
                def fetch(token):
                    body = {'issueIdsOrKeys': batch, 'maxResults': 100}
                    if token is not None:
                        body['nextPageToken'] = token
                    return self.client.request('POST', API + '/changelog/bulkfetch', body)

                try:
                    first = fetch(None)
                except HostError as error:
                    if error.status != 404:
                        findings.failed('bulk changelog', error)
                        incomplete.update(batch)
                        continue
                    fallback = True
                else:
                    read = Findings()
                    pages = cursor_pages(lambda token: first if token is None else fetch(token), 'issueChangeLogs',
                                         lambda page: jira_cursor(page, bulk=True), read, 'bulk changelog')
                    for item in pages:
                        try:
                            issue_id = text(item['issueId'])
                            if issue_id not in ids:
                                raise ValueError('Unexpected issue id')
                            results[by_id[issue_id]].extend(array(item['changeHistories']))
                        except BAD_SHAPE:
                            read.malformed('bulk changelog')
                    if not read.complete:
                        incomplete.update(batch)
                        findings.complete = False
                        findings.gaps.extend(read.gaps)
            if fallback:
                for key in batch:
                    read = Findings()
                    def fetch_offset(offset):
                        return self.client.request('GET', API + '/issue/' + key + '/changelog?' +
                                                   urlencode({'startAt': offset, 'maxResults': 100}))

                    results[key] = list(offset_pages(fetch_offset, 'values', read, key + ' changelog'))
                    if not read.complete:
                        incomplete.add(key)
                        findings.complete = False
                        findings.gaps.extend(read.gaps)
        return results, incomplete

    def comments(self, key, findings):
        def fetch(offset):
            return self.client.request('GET', API + '/issue/' + key + '/comment?' +
                                       urlencode({'startAt': offset, 'maxResults': 100}))

        return offset_pages(fetch, 'comments', findings, key + ' comments')

    def snapshot(self, mapping, *, with_events=False):
        findings = Findings()
        resolved = self._resolve(mapping, findings)
        issues, records, unmapped, events = {}, {}, [], []
        results = mapping.get('test_results', {})
        result_source = results.get('source')
        issue_ids = set()
        for item in self.search(mapping, resolved, findings):
            key, work_type = 'search', None
            try:
                key = validate_issue_key(item['key'])
                fields = item['fields']
                project = text(fields['project']['key'])
                work_type = text(fields['issuetype']['name'])
                type_id = text(fields['issuetype']['id'])
                kind = resolved['types'].get(project, {}).get(type_id)
                if not kind or key.rsplit('-', 1)[0] != project:
                    raise ValueError('Unmapped type or project')
                if kind == 'ignore':
                    continue
                if key in issues or text(item['id']) in issue_ids:
                    raise ValueError('Duplicate issue identity')
                host_status = text(fields['status']['name'])
                if host_status not in resolved['status_names'][project][type_id]:
                    findings.add('RDS703', key, 'Issue status does not match discovered workflow.')
                groups = status_groups(mapping, kind)
                status = next((name for name, labels in groups.items() if host_status in labels), 'unknown')
                if kind == 'requirement':
                    level = mapping.get('requirement_level', {})
                    value = plain(fields.get(resolved['fields'].get(level.get('field'))))
                    kind = level.get('map', {}).get(value, level.get('default', 'req'))
                record = normal_record(key, kind, text(fields['summary']), status, host_status, 'jira',
                                       self.site + '/browse/' + key, work_type=work_type, updated=fields.get('updated'))
                for name in mapping.get('content_fields', []):
                    if name in resolved['fields']:
                        record['fields'][name] = fields.get(resolved['fields'][name])
                for role, rule in mapping.get('roles', {}).items():
                    value = fields.get(resolved['fields'].get(rule['field']))
                    if any(plain(x) == rule['contains'] for x in (value if isinstance(value, list) else [value])):
                        record['roles'].append(role)
                if kind == 'tr':
                    record['fields']['outcome'] = 'unknown'
                    if result_source == 'field' and results['field'] in resolved['fields']:
                        value = plain(fields.get(resolved['fields'][results['field']]))
                        set_outcome(record, 'jira-field', value, results['map'], findings)
                if work_type == 'Specification' and mapping.get('preset') == 'design-control' and host_status == 'Done':
                    record['fields']['host_verified'] = True
                records[key] = record
                issues[key] = item
                issue_ids.add(item['id'])
            except BAD_SHAPE:
                reason = 'Issue is unmapped, outside configured projects, duplicated or missing required data.'
                findings.add('RDS707', key, reason)
                unmapped.append({'key': key, 'work_type': work_type, 'reason': reason})

        self._link_records(mapping, issues, records, resolved, findings)
        histories, incomplete = self.histories(issues, findings)
        content_ids = {resolved['fields'][name]: name for name in mapping.get('content_fields', [])
                       if name in resolved['fields']}
        content_labels = set(content_ids.values())
        cr = mapping.get('change_request', {})
        for key, record in records.items():
            fields = issues[key]['fields']
            revision_fields = {name: record['fields'][name] for name in content_labels}
            record['revision'] = revision(revision_fields, record['links'], record['external_refs'])
            ev, valid = self._history_events(key, histories[key], findings)
            kind = resolved['types'][fields['project']['key']][fields['issuetype']['id']]
            approved = set(status_groups(mapping, kind).get('approved', []))
            trusted_history = valid and key not in incomplete
            if kind == 'cr' and cr:
                self._cr_approval(record, ev if trusted_history else [], fields, resolved, cr)
            elif trusted_history and record['host_status'] in approved and not (kind == 'tr' and result_source == 'field'):
                # Do not silently rebind an approval within a run of approved statuses.
                latest = self._current_approval(ev, record['host_status'], approved)
                if latest:
                    record['approval'] = self._approval(latest)
            if 'approval' in record:
                chosen = record['approval']
                changed = [e for e in ev if e['at'] > chosen['on'] and
                           (e['kind'] == 'link' or (e['kind'] == 'field' and
                            (e['field'] in content_labels or e['field'] in content_ids)))]
                record['fields']['changed_after_approval'] = changed
                record['stale'] = bool(changed)
                if record['stale'] and kind == 'cr' and cr:
                    record['fields']['change_request']['approved'] = False
                    record['fields']['change_request']['authorised'] = False
            record['roles'] = sorted(set(record['roles']))
            if with_events:
                events.extend(ev)
                events.extend(self._extra_events(key, fields, findings))
                record['host']['audit_status_groups'] = groups = status_groups(mapping, kind)
                if kind == 'cr' and cr:
                    groups['approved'] = cr['approved']
                if kind == 'tr' and result_source == 'field':
                    groups.pop('approved', None)
        source = {}
        if result_source == 'xray-cloud':
            records, events = self._xray_records(results['map'], issues, records, events, content_labels, findings)
            source['test_results'] = 'xray-cloud'
        elif result_source == 'field':
            source['test_results'] = 'jira-field'
        return snapshot(mapping, 'jira', self.site, findings, records.values(), events=events,
                        unmapped=unmapped, projects=mapping['projects'], query=mapping['jql'],
                        approval_evidence_level=1, link_history_complete=None, test_execution_outcomes=bool(result_source),
                        with_events=with_events, audit_content_ids=sorted(content_ids) if with_events else [], **source)

    def _xray_records(self, outcomes, issues, records, events, content_labels, findings):
        executions = {issues[key]['id']: key for key, record in records.items() if record['type'] == 'tr'}
        expanded = {key: record for key, record in records.items() if record['type'] != 'tr'}
        by_execution = defaultdict(list)
        try:
            xray = Xray(self.xray_transport)
        except HostError as error:
            findings.failed('Xray Cloud', error)
        else:
            for key, runs, empty in xray.runs(executions, findings):
                execution = records[key]
                if empty:
                    expanded[key] = execution
                for test_key, host_status, final, finished in runs:
                    try:
                        validate_issue_key(test_key)
                        run_id = key + ':' + test_key
                        if run_id in expanded:
                            raise ValueError('Repeated run identity')
                    except BAD_SHAPE:
                        findings.malformed(key + ' Xray run identity')
                        continue
                    links = dict(execution['links'], result_of=[test_key])
                    fields = dict(execution['fields'], execution=key, run_status=host_status)
                    if finished is not None:
                        fields['finished_on'] = finished
                    host = dict(execution['host'])
                    if 'audit_status_groups' in host:
                        host['audit_status_groups'] = {name: labels for name, labels in host['audit_status_groups'].items()
                                                       if name != 'approved'}
                    row = dict(execution, id=run_id, title=f'{test_key} in {key}', fields=fields, links=links,
                               host=host, stale=False)
                    row.pop('approval', None)
                    fields.pop('changed_after_approval', None)
                    set_outcome(row, 'xray-cloud', host_status, outcomes, findings, final=final)
                    recorded_content = {name: execution['fields'][name] for name in content_labels}
                    row['revision'] = revision(recorded_content, links, row['external_refs'])
                    expanded[run_id] = row
                    by_execution[key].append(run_id)
        # Execution events are Jira history, not Xray completion or approval evidence.
        exported_events = [dict(event, record=run_id) for event in events
                           for run_id in by_execution.get(event['record'], [event['record']]) if run_id in expanded]
        return expanded, exported_events

    def _link_records(self, mapping, issues, records, resolved, findings):
        observed, invalid = defaultdict(list), set()
        for key, item in issues.items():
            try:
                for link in array(item['fields']['issuelinks']):
                    lid = None
                    try:
                        lid = text(link['id'])
                        link_type = link['type']
                        rule = resolved['links'].get(text(link_type['id']))
                        if rule is None:
                            continue
                        if any(link_type[k] != rule[v] for k, v in
                               (('name', 'type'), ('outward', 'outward'), ('inward', 'inward'))):
                            raise ValueError('Link metadata differs from discovery')
                        if ('outwardIssue' in link) == ('inwardIssue' in link):
                            raise ValueError('Expected exactly one endpoint')
                        outward = 'outwardIssue' in link
                        other = validate_issue_key(link['outwardIssue' if outward else 'inwardIssue']['key'])
                        if key == other:
                            raise ValueError('Self-link')
                        ends = (key, other) if outward else (other, key)
                        observed[lid].append((key, ends, link_type['id'], rule))
                    except BAD_SHAPE:
                        if lid is not None:
                            invalid.add(lid)
                        findings.add('RDS706', key, 'Invalid or conflicting link endpoint.')
            except BAD_SHAPE:
                findings.malformed(key + ' links')
        for lid, views in observed.items():
            if lid in invalid:
                continue
            _, ends, link_type, rule = views[0]
            expected = set(ends).intersection(records)
            if ({key for key, _, _, _ in views} != expected or len(views) != len(expected)
                    or any(v[1] != ends or v[2] != link_type for v in views)):
                findings.add('RDS706', lid, 'Mapped link ends are missing or disagree; edge not exported.')
                continue
            source, target = ends if rule['stored_on'] == 'outward' else ends[::-1]
            if source not in records:
                continue
            record = records[source]
            kind = rule['as']
            if rule['type'] in mapping.get('change_request', {}).get('scope_links', []):
                if record['type'] != 'cr':
                    findings.add('RDS706', lid, 'Scope link does not originate from a mapped change request.')
                    continue
                kind = 'affects'
            if target not in records or kind == 'external':
                if target not in records and kind == 'affects':
                    record['links'].setdefault(kind, []).append(target)
                else:
                    record['external_refs'].append({'kind': rule.get('external_kind', kind), 'key': target,
                                                    'url': self.site + '/browse/' + target})
                continue
            if kind == 'test_target':
                target_type = records[target]['type']
                if target_type == 'un':
                    kind = 'validates'
                elif target_type in {'sys', 'sw', 'req', 'spec', 'rc'}:
                    kind = 'verifies'
                else:
                    findings.add('RDS706', lid, 'Test link target is not a mapped need, requirement or specification.')
                    continue
            record['links'].setdefault(kind, []).append(target)
            if rule.get('role'):
                for key in (source, target):
                    if records[key]['type'] == 'tc':
                        records[key]['roles'].append(rule['role'])
        for record in records.values():
            record['links'] = {kind: sorted(set(targets)) for kind, targets in record['links'].items()}
            record['external_refs'] = sorted({canonical(ref): ref for ref in record['external_refs']}.values(), key=canonical)

    @staticmethod
    def _history_events(key, histories, findings):
        events, seen, valid = [], set(), True
        for history in histories:
            try:
                hid = text(history['id'])
                if hid in seen:
                    raise ValueError('Repeated changelog history')
                seen.add(hid)
                at = utc(text(history['created']))
                user = actor(history.get('author') or {})
                for item in array(history['items']):
                    label = text(item['field'])
                    field = item.get('fieldId') or label
                    kind = ('status' if label == 'status' else 'link' if label.lower() in
                            ('link', 'issuelinks', 'issue links') or field == 'issuelinks' else 'field')
                    events.append(dict(record=key, at=at, original_at=history['created'], actor=user,
                                       kind=kind, field=field, host_id=hid,
                                       **{'from': item.get('fromString', item.get('from')),
                                          'to': item.get('toString', item.get('to'))}))
            except BAD_SHAPE:
                findings.malformed(key + ' changelog')
                valid = False
        return sorted(events, key=lambda event: event['at']), valid

    @staticmethod
    def _current_approval(events, current, approved):
        for event in reversed(events):
            if event['kind'] != 'status':
                continue
            if event['to'] != current:
                return None
            if event['from'] not in approved:
                return event if event['from'] and event['actor']['id'] else None
            current = event['from']
        return None

    @staticmethod
    def _approval(event):
        return {'by': event['actor']['id'], 'on': event['at'], 'via': 'jira_changelog', 'status': event['to']}

    def _cr_approval(self, record, events, fields, resolved, config):
        steps = {}
        selected = {}
        # Only steps after the latest return to their source status can count.
        for step in config['approval_steps']:
            event = None
            for candidate in events:
                if candidate['kind'] != 'status':
                    continue
                if candidate['to'] == step['from']:
                    event = None
                if candidate['from'] == step['from'] and candidate['to'] == step['to']:
                    event = candidate if candidate['actor']['id'] else None
            if event is None:
                continue
            name = step['name']
            selected[name] = event
            found = self._approval(event)
            field_id = resolved['fields'].get(step.get('approvers_field'))
            users = fields.get(field_id) if field_id else None
            if users is not None:
                users = users if isinstance(users, list) else [users]
                if all(isinstance(user, dict) and user.get('accountId') for user in users):
                    found['actor_in_approvers'] = found['by'] in {user['accountId'] for user in users}
            steps[name] = found
        status = record['host_status']
        approved = status in config['approved'] and 'request' in steps
        authorised = (approved and status in config['authorised'] and 'proposal' in steps and
                      selected['proposal']['at'] >= selected['request']['at'])
        record['fields']['change_request'] = {'approved': approved, 'authorised': authorised, 'approval_steps': steps}
        if approved:
            record['approval'] = self._approval(selected['proposal' if authorised else 'request'])

    def _extra_events(self, key, fields, findings):
        if fields.get('created'):
            try:
                yield dict(record=key, at=utc(fields['created']), original_at=fields['created'],
                           actor=actor(fields.get('creator') or {}), kind='create', field=None,
                           host_id=key, **{'from': None, 'to': None})
            except BAD_SHAPE:
                findings.malformed(key + ' creation')
        for comment in self.comments(key, findings):
            try:
                value = dict(record=key, at=utc(text(comment['created'])), actor=actor(comment['author']),
                             original_at=comment['created'], kind='comment', field='comment', host_id=text(comment['id']),
                             **{'from': None, 'to': comment['body']})
                yield value
                if comment.get('updated') and utc(comment['updated']) != value['at']:
                    yield dict(value, kind='comment_edit', at=utc(comment['updated']), original_at=comment['updated'],
                               actor=actor(comment.get('updateAuthor') or {}))
            except BAD_SHAPE:
                findings.malformed(key + ' comments')


def check_register(mapping, transport=None, *, baselines=None):
    config = register_mapping(mapping, 'jira')
    jira = Jira(transport)
    read, seen, rows = Findings(), set(), []
    names = sorted(set(config['fields'].values()) | set(config['content_fields']))

    def fetch(token):
        body = {'jql': config['jql'], 'fields': names, 'maxResults': 100}
        if token is not None:
            body['nextPageToken'] = token
        return jira.client.request('POST', API + '/search/jql', body)

    for item in cursor_pages(fetch, 'issues', jira_cursor, read, 'register search'):
        obj = 'register search'
        try:
            obj = validate_issue_key(item['key'])
            if obj in seen:
                raise ValueError('Repeated issue')
            seen.add(obj)
            fields = item['fields']
            row = {'object': obj, 'live_fingerprint': None, 'baseline_fingerprint': None}
            for key, name in config['fields'].items():
                value = fields.get(name)
                row[key] = actors(value, 'accountId') if key in ('owner', 'approved_by') else scalar(plain(value))
            rows.append(row)
            row['live_fingerprint'] = revision({name: fields[name] for name in config['content_fields']}, {})
        except BAD_SHAPE:
            read.malformed(obj)
    return check_rows(rows, config, read, baselines, 'issue', jira.site)


def update_draft_fields(site, key, values, mapping, transport, write=False, fingerprint=None):
    try:
        validate_issue_key(key)
        if not re.fullmatch(SITE, site):
            raise ValueError('Invalid Jira site')
    except BAD_SHAPE:
        raise HostError('RDS702', 'Expected a Jira Cloud origin and issue key.') from None
    _, selected = draft_values(mapping, 'jira', values,
                               lambda field: re.fullmatch(r'customfield_[1-9][0-9]*', field) is not None)
    fields = {field: {'version': 1, 'type': 'doc', 'content': [
        {'type': 'paragraph', 'content': [{'type': 'text', 'text': line}] if line else []}
        for line in value.split('\n')]} for field, value in selected.items()}
    body = {'fields': fields}
    result = dict(comment_preview(site, key, body, write, fingerprint), ceiling=DRAFT_CEILING)
    if write is not True:
        return result
    jira = Jira(transport)
    if jira.site != site:
        raise HostError('RDS708', 'Write target does not match RDS_JIRA_SITE.')
    path = API + '/issue/' + key
    jira.client.request('PUT', path, body, retry=False, allow_empty=True)
    return verify_draft(result, lambda: jira.client.request('GET', path + '?' +
                                                          urlencode({'fields': ','.join(sorted(fields))})),
                        lambda issue: all(issue['fields'][field] == value for field, value in fields.items()))


def add_comment(site, issue_key, adf_body, transport=None, write=False, *, fingerprint=None, properties=None):
    try:
        key = validate_issue_key(issue_key)
        if not re.fullmatch(SITE, site) or adf_body['type'] != 'doc' or adf_body['version'] != 1:
            raise ValueError('Invalid comment target or body')
        array(adf_body['content'])
        if properties is not None:
            for prop in array(properties):
                text(prop['key'])
                canonical(prop['value'])
    except BAD_SHAPE:
        raise HostError('RDS702', 'Expected a Jira Cloud origin, issue key and ADF document.') from None
    body = {'body': adf_body}
    if properties is not None:
        body['properties'] = properties
    result = comment_preview(site, key, body, write, fingerprint)
    if write is True:
        jira = Jira(transport)
        if jira.site != site:
            raise HostError('RDS708', 'Write target does not match RDS_JIRA_SITE.')
        posted = jira.client.request('POST', API + '/issue/' + quote(key, safe='') + '/comment', body, retry=False)
        try:
            result.update(written=True, comment_id=text(posted['id']))
        except BAD_SHAPE:
            raise HostError('RDS700', 'Comment write not confirmed by the response; do not retry blindly.') from None
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    discover = commands.add_parser('discover')
    discover.add_argument('mapping', nargs='?')
    discover.add_argument('--site-env', action='store_true', help='Use RDS_JIRA_SITE (always required).')
    discover.add_argument('--project', action='append')
    commands.add_parser('check-mapping').add_argument('mapping')
    export = commands.add_parser('snapshot')
    export.add_argument('mapping')
    export.add_argument('--out', required=True)
    export.add_argument('--with-events', action='store_true')
    register_arguments(commands.add_parser('check-register'))
    args = parser.parse_args(argv)
    try:
        if args.command == 'check-register':
            return register_output(check_register(load_mapping(args.mapping), baselines=args.baselines), args)
        if args.command == 'discover':
            if args.mapping and args.project:
                raise HostError('RDS702', 'Supply a mapping or --project, not both.')
            if not args.mapping and not args.project:
                projects = []
            else:
                raw = load_mapping(args.mapping) if args.mapping else {'projects': args.project}
                projects = prepare_mapping(raw, discover=True)['projects']
            result = Jira().discover(projects)
        else:
            mapping = prepare_mapping(load_mapping(args.mapping))
            jira = Jira()
            if args.command == 'check-mapping':
                resolved, gaps = jira.check_mapping(mapping)
                result = {'complete': not any(g['code'] != 'RDS705' for g in gaps),
                          'gaps': gaps, 'resolved': {k: v for k, v in resolved.items() if k != 'status_names'}}
            else:
                result = jira.snapshot(mapping, with_events=args.with_events)
                write_snapshot(result, args.out)
        if args.command != 'snapshot':
            print(json.dumps(result, sort_keys=True))
        print_gaps(result['gaps'])
        return int(not result['complete'])
    except HostError as error:
        return cli_error(error)
    except OSError:
        return cli_error(HostError('RDS700', 'Could not write the snapshot.'))


if __name__ == '__main__':
    raise SystemExit(main())
