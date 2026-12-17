"""Read Notion data sources and mapped page properties."""
import argparse
import json
import re
from urllib.parse import quote, unquote, urlencode

from rds_hosts import (BAD_SHAPE, Client, Findings, HostError, array, cli_error,
                       comment_preview, credential, cursor_pages, expand_mapping,
                       digest, load_mapping, normal_record, print_gaps, revision,
                       snapshot, text, utc, write_snapshot)
from rds_drafts import CEILING as DRAFT_CEILING, draft_values, protected_fields, verify_draft
from rds_register import (CEILING as REGISTER_CEILING, actors, check_rows, register_arguments,
                          register_mapping, register_output, save_page_baseline, scalar)
from validate import LINKS, TYPES

SITE = 'https://api.notion.com'
NOTION_VERSION = '2026-12-01'
PROPERTY_TYPES = {'title', 'rich_text', 'select', 'status', 'people', 'date', 'relation',
                  'number', 'url', 'unique_id'}


def notion_id(value):
    if not isinstance(value, str) or not re.fullmatch(
            r'(?:[0-9a-fA-F]{32}|[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})', value):
        raise ValueError('Expected Notion id')
    return value


def requirements(config):
    expected = {}

    def expect(name, types):
        expected.setdefault(text(name), set(PROPERTY_TYPES)).intersection_update(types)

    expect(config['title_property'], {'title', 'rich_text'})
    if config.get('id_property') is not None:
        expect(config['id_property'], {'title', 'rich_text', 'number', 'unique_id'})
    if config.get('status_property') is not None:
        expect(config['status_property'], {'select', 'status'})
    for name in array(config.get('content_fields', [])):
        expect(name, PROPERTY_TYPES - {'relation'})
    for name in config.get('relations', {}):
        expect(name, {'relation'})
    return expected


def prepare_mapping(mapping):
    mapping = expand_mapping(mapping, 'notion')
    try:
        configs = mapping['record_types']
        if not configs:
            raise ValueError('No record types')
        for record_type, config in configs.items():
            if record_type not in set(TYPES) | {'req'}:
                raise ValueError('Unknown record type')
            identifiers = [config[k] for k in ('data_source_id', 'database_id') if k in config]
            if len(identifiers) != 1:
                raise ValueError('Expected exactly one identifier')
            notion_id(identifiers[0])
            if not all(requirements(config).values()):
                raise ValueError('Conflicting property types')
            for kind in config.get('relations', {}).values():
                if kind not in set(LINKS) | {'affects', 'evidence'}:
                    raise ValueError('Unknown link kind')
            for name, value in config.get('statuses', {}).items():
                text(name)
                text(value)
        return mapping
    except BAD_SHAPE:
        raise HostError('RDS702', 'Invalid Notion mapping; use record types, ids and properties.') from None


def continuation(page):
    if type(page['has_more']) is not bool:
        raise ValueError('Expected has_more')
    return page['has_more'] or page.get('next_cursor') is not None, page.get('next_cursor')


def rich_text(items):
    return ''.join(part['plain_text'] if 'plain_text' in part else part['text']['content']
                   for part in array(items))


def property_value(prop):
    kind = prop['type']
    value = prop[kind]
    if kind in ('title', 'rich_text'):
        return rich_text(value)
    if kind in ('select', 'status'):
        return value['name'] if value is not None else None
    if kind == 'unique_id':
        return f"{value['prefix']}-{value['number']}" if value.get('prefix') else str(value['number'])
    return value


class Notion:
    def __init__(self, transport=None):
        self.client = Client(SITE, {'Authorization': 'Bearer ' + credential('RDS_NOTION_TOKEN'),
                                    'Notion-Version': NOTION_VERSION}, transport)

    def data_source(self, config):
        if 'data_source_id' in config:
            return config['data_source_id']
        db = self.client.request('GET', '/v1/databases/' + config['database_id'])
        sources = array(db['data_sources'])
        if len(sources) != 1:
            raise HostError('RDS710', 'Database does not expose exactly one data source; supply data_source_id.')
        return notion_id(sources[0]['id'])

    def check_mapping(self, mapping):
        findings = Findings()
        for record_type, config in sorted(mapping['record_types'].items()):
            try:
                source = self.data_source(config)
                schema = self.client.request('GET', '/v1/data_sources/' + source)['properties']
                if not isinstance(schema, dict):
                    raise ValueError('Expected a property map')
                for name, allowed in sorted(requirements(config).items()):
                    definition = schema.get(name)
                    if not isinstance(definition, dict) or definition.get('type') not in allowed:
                        findings.add('RDS711', record_type, f'Property {name!r} missing or not one of {", ".join(sorted(allowed))}.')
            except HostError as error:
                findings.failed(record_type, error)
            except BAD_SHAPE:
                findings.malformed(record_type)
        return findings.gaps

    def query(self, source, findings):
        def fetch(cursor):
            body = {'page_size': 100}
            if cursor is not None:
                body['start_cursor'] = cursor
            page = self.client.request('POST', '/v1/data_sources/' + source + '/query', body)
            if (page.get('request_status') or {}).get('type') == 'incomplete':
                findings.add('RDS701', source, 'Data source query reports incomplete results.')
            return page

        return cursor_pages(fetch, 'results', continuation, findings, source)

    def relation(self, page, prop, findings):
        embedded = array(prop['relation'])
        flag = prop.get('has_more')
        if flag is False or (flag is None and len(embedded) < 25):
            return [notion_id(item['id']) for item in embedded]
        if flag is not True and flag is not None:
            raise ValueError('Invalid relation continuation flag')
        property_id = unquote(text(prop['id']))
        if property_id in ('.', '..'):
            raise ValueError('Invalid property identifier')
        path = '/v1/pages/' + page + '/properties/' + quote(property_id, safe='')

        def fetch(cursor):
            params = {'page_size': 100}
            if cursor is not None:
                params['start_cursor'] = cursor
            return self.client.request('GET', path + '?' + urlencode(params))

        return [notion_id(item['relation']['id'])
                for item in cursor_pages(fetch, 'results', continuation, findings, page)]

    def page_record(self, page, record_type, config, findings):
        page_id = notion_id(page['id'])
        props = page['properties']
        for name, allowed in requirements(config).items():
            if props[name]['type'] not in allowed:
                raise ValueError('Unexpected property type')
        key = property_value(props[config['id_property']]) if config.get('id_property') else page_id
        if type(key) in (float, int):
            key = str(key)
        title = property_value(props[config['title_property']])
        status = property_value(props[config['status_property']]) if config.get('status_property') else None
        record = normal_record(text(key), record_type, title, config.get('statuses', {}).get(status, 'unknown'),
                               status, 'notion', page.get('url'), work_type=record_type,
                               updated=page.get('last_edited_time'), last_edited_by=page.get('last_edited_by'),
                               page_id=page_id)
        for field in config.get('content_fields', []):
            record['fields'][field] = property_value(props[field])
        for name, kind in config.get('relations', {}).items():
            record['links'].setdefault(kind, []).extend(self.relation(page_id, props[name], findings))
        return record

    def snapshot(self, mapping):
        findings = Findings()
        records = {}
        ids = set()
        sources = {}
        unmapped = []
        for record_type, config in sorted(mapping['record_types'].items()):
            try:
                source = self.data_source(config)
                sources[record_type] = source
                for page in self.query(source, findings):
                    try:
                        record = self.page_record(page, record_type, config, findings)
                        page_id = record['host']['page_id']
                        page_key = page_id.replace('-', '').lower()
                        if page_key in records or record['id'] in ids:
                            raise ValueError('Duplicate page or record id')
                        ids.add(record['id'])
                        records[page_key] = record
                    except BAD_SHAPE:
                        key = page.get('id') if isinstance(page, dict) else None
                        key = key if isinstance(key, str) else record_type
                        reason = 'Page has missing, incompatible or duplicate mapped values.'
                        findings.add('RDS707', key, reason)
                        unmapped.append({'key': key, 'work_type': record_type, 'reason': reason})
            except HostError as error:
                findings.failed(record_type, error)
            except BAD_SHAPE:
                findings.malformed(record_type)
        for record in records.values():
            links = record['links']
            for kind, targets in sorted(links.items()):
                internal = set()
                for target in sorted(set(targets)):
                    target_record = records.get(target.replace('-', '').lower())
                    if target_record:
                        internal.add(target_record['id'])
                    else:
                        record['external_refs'].append({'kind': kind, 'key': target})
                if internal:
                    links[kind] = sorted(internal)
                else:
                    del links[kind]
            record['revision'] = revision(dict(record['fields'], title=record['title']),
                                          links, record['external_refs'])
        return snapshot(mapping, 'notion', SITE, findings, records.values(), unmapped=unmapped,
                        data_sources=sources, approval_evidence_level=0, edit_history=False)


READ_CEILING = ('Visible structure only. This does not establish edit history, execution, approval or authenticated identity.')


def _page_path(page_id):
    try:
        return '/v1/pages/' + notion_id(page_id)
    except BAD_SHAPE:
        raise HostError('RDS702', 'Expected a Notion page id.') from None


def page_activity(page_id, transport=None):
    """Return visible creation and last-edit metadata, not page history."""
    path = _page_path(page_id)
    page = Notion(transport).client.request('GET', path)
    try:
        result = {key: page[key] for key in ('created_time', 'created_by', 'last_edited_time',
                                             'last_edited_by', 'archived', 'in_trash')}
        if any(type(result[key]) is not bool for key in ('archived', 'in_trash')):
            raise ValueError('Invalid page flags')
        for key in ('created_by', 'last_edited_by'):
            notion_id(result[key]['id'])
        for key in ('created_time', 'last_edited_time'):
            utc(text(result[key]))
    except BAD_SHAPE:
        raise HostError('RDS701', 'Missing or malformed page activity.') from None
    return dict(result, page_id=page_id, complete=True, edit_history=False, ceiling=READ_CEILING)


_RICH_BLOCKS = {'paragraph', 'heading_1', 'heading_2', 'heading_3', 'heading_4', 'bulleted_list_item',
                'numbered_list_item', 'to_do', 'toggle', 'quote', 'callout', 'code'}


def _block_text(kind, payload):
    if kind == 'table_row':
        return [rich_text(cell) for cell in array(payload['cells'])]
    if kind in {'child_page', 'child_database'}:
        return text(payload['title'])
    if kind == 'equation':
        return text(payload['expression'])
    if kind in _RICH_BLOCKS:
        return rich_text(payload['rich_text'])
    if 'caption' in payload:
        return rich_text(payload['caption'])
    return ''


def fingerprint(page_id, transport=None, *, expected_last_edit=None):
    """Hash the ordered visible block types and text, or raise without a hash."""
    path = _page_path(page_id)
    client = Notion(transport).client
    seen = {page_id.replace('-', '').lower()}

    def last_edit():
        value = text(client.request('GET', path)['last_edited_time'])
        utc(value)
        return value

    def children(parent, depth):
        if depth > 8:
            raise ValueError('Depth limit exceeded')
        cursor, cursors, blocks = None, set(), []
        for _ in range(50):
            params = {'page_size': 100}
            if cursor is not None:
                params['start_cursor'] = cursor
            page = client.request('GET', '/v1/blocks/' + parent + '/children?' + urlencode(params))
            more, cursor = page['has_more'], page.get('next_cursor')
            if type(more) is not bool or (not more and cursor is not None):
                raise ValueError('Missing or inconsistent continuation')
            if more:
                cursor = text(cursor)
                if cursor in cursors:
                    raise ValueError('Repeated cursor')
                cursors.add(cursor)
            batch = array(page['results'])
            if len(batch) > 100:
                raise ValueError('Too many results for page size')
            for block in batch:
                block_id = notion_id(block['id'])
                key = block_id.replace('-', '').lower()
                if key in seen or len(seen) > 5000:
                    raise ValueError('Repeated block id or block limit exceeded')
                seen.add(key)
                kind, nested = text(block['type']), block['has_children']
                if kind == 'unsupported' or type(nested) is not bool or not isinstance(block[kind], dict):
                    raise ValueError('Unsupported or malformed block')
                value = _block_text(kind, block[kind])
                blocks.append({'type': kind, 'text': value,
                               'children': children(block_id, depth + 1) if nested else []})
            if not more:
                return blocks
        raise ValueError('Pagination limit exceeded')

    try:
        before = last_edit()
        if expected_last_edit is not None and before != expected_last_edit:
            raise HostError('RDS721', 'Page changed during read.')
        blocks = children(page_id, 1)
        if last_edit() != before:
            raise HostError('RDS721', 'Page changed during read.')
        return {'page_id': page_id, 'fingerprint': digest(blocks), 'read_at': utc(),
                'last_edited_time': before, 'complete': True, 'ceiling': READ_CEILING}
    except BAD_SHAPE:
        raise HostError('RDS720', 'Incomplete Notion block read: malformed, repeated, unsupported or over limit.') from None


def baseline(page_id, document, revision, out, transport=None):
    def capture():
        value = fingerprint(page_id, transport)
        return {key: value[key] for key in ('page_id', 'fingerprint', 'read_at', 'last_edited_time')}

    return save_page_baseline(out, document, revision, capture)


def check_register(mapping, transport=None, *, baselines=None):
    config = register_mapping(mapping, 'notion')
    try:
        source = notion_id(config['data_source_id'])
    except BAD_SHAPE:
        raise HostError('RDS722', 'The Notion register requires a data source id.') from None
    reader = Notion(transport)
    read, seen, rows = Findings(), set(), []
    for page in reader.query(source, read):
        obj = source
        try:
            obj = notion_id(page['id'])
            canonical_id = obj.lower().replace('-', '')
            if canonical_id in seen:
                raise ValueError('Repeated page')
            seen.add(canonical_id)
            props = page['properties']
            row = {'object': obj, 'live_fingerprint': None, 'baseline_fingerprint': None}
            for key, name in config['fields'].items():
                prop = props.get(name)
                value = property_value(prop) if prop is not None else None
                if key in ('owner', 'approved_by'):
                    row[key] = actors(value, 'id')
                else:
                    if key in ('approved_at', 'effective_date') and isinstance(value, dict):
                        value = value.get('start')
                    row[key] = scalar(value)
            rows.append(row)
            last_edit = text(page['last_edited_time'])
            row['live_fingerprint'] = fingerprint(obj, transport, expected_last_edit=last_edit)['fingerprint']
        except HostError as error:
            read.failed(obj, error)
        except BAD_SHAPE:
            read.malformed(obj)
    return check_rows(rows, config, read, baselines, 'page', SITE)


def _draft_text(value):
    return {'rich_text': [{'type': 'text', 'text': {'content': value[i:i + 2000]}}
                          for i in range(0, len(value), 2000)]}


def update_draft_fields(page_id, values, mapping, transport, write=False, fingerprint=None):
    path = _page_path(page_id)
    mapping, selected = draft_values(mapping, 'notion', values, lambda field: bool(field.strip()))
    properties = {field: _draft_text(value) for field, value in selected.items()}
    if 'draft_state' in mapping:
        state = mapping['draft_state']
        properties[state['field']] = {'select': {'name': state['value']}}
    if 'draft_fingerprint' in mapping:
        properties[mapping['draft_fingerprint']] = _draft_text(digest(properties))
    body = {'properties': properties}
    result = dict(comment_preview(SITE, page_id, body, write, fingerprint), ceiling=DRAFT_CEILING)
    if write is not True:
        return result
    client = Notion(transport).client
    current = client.request('GET', path)
    try:
        blocked = {unquote(field) for field in protected_fields(mapping)}
        for field, update in properties.items():
            target = current['properties'][field]
            if target['type'] not in update or unquote(text(target['id'])) in blocked:
                raise ValueError('Unexpected or protected property')
    except BAD_SHAPE:
        raise HostError('RDS728', 'Draft property is absent, has the wrong type or aliases a protected property.') from None
    client.request('PATCH', path, body, retry=False)

    def matches(page):
        observed = page['properties']
        return all(rich_text(observed[field]['rich_text']) == rich_text(value['rich_text'])
                   if 'rich_text' in value else observed[field]['select']['name'] == value['select']['name']
                   for field, value in properties.items())

    return verify_draft(result, lambda: client.request('GET', path), matches)


def add_comment(page_id, rich_text_body, transport=None, write=False, *, fingerprint=None):
    try:
        notion_id(page_id)
        for part in array(rich_text_body):
            if part['type'] == 'text' and len(part['text']['content']) > 2000:
                raise ValueError('Text fragment too long')
    except BAD_SHAPE:
        raise HostError('RDS702', 'Expected a Notion page id and a valid rich-text array.') from None
    body = {'parent': {'page_id': page_id}, 'rich_text': rich_text_body}
    result = comment_preview(SITE, page_id, body, write, fingerprint)
    if write is True:
        response = Notion(transport).client.request('POST', '/v1/comments', body, retry=False)
        try:
            result.update(written=True, comment_id=notion_id(response['id']))
        except BAD_SHAPE:
            raise HostError('RDS700', 'Comment write not confirmed by the response; do not retry blindly.') from None
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('check-mapping').add_argument('mapping')
    export = commands.add_parser('snapshot')
    export.add_argument('mapping')
    export.add_argument('--out', required=True)
    for name in ('page-activity', 'fingerprint'):
        commands.add_parser(name).add_argument('page_id')
    capture = commands.add_parser('baseline')
    capture.add_argument('page_id')
    for option in ('--document', '--revision', '--out'):
        capture.add_argument(option, required=True)
    register_arguments(commands.add_parser('check-register'))
    args = parser.parse_args(argv)
    try:
        if args.command == 'check-register':
            return register_output(check_register(load_mapping(args.mapping), baselines=args.baselines), args)
        if args.command in ('page-activity', 'fingerprint', 'baseline'):
            if args.command == 'baseline':
                result = dict(baseline(args.page_id, args.document, args.revision, args.out),
                              ceiling=REGISTER_CEILING)
            else:
                read = page_activity if args.command == 'page-activity' else fingerprint
                result = read(args.page_id)
            print(json.dumps(result, sort_keys=True))
            return 0
        mapping = prepare_mapping(load_mapping(args.mapping))
        notion = Notion()
        if args.command == 'check-mapping':
            gaps = notion.check_mapping(mapping)
            print(json.dumps({'complete': not gaps, 'gaps': gaps}, sort_keys=True))
            print_gaps(gaps)
            return int(bool(gaps))
        value = notion.snapshot(mapping)
        write_snapshot(value, args.out)
        print_gaps(value['gaps'])
        return int(not value['complete'])
    except HostError as error:
        return cli_error(error)
    except OSError:
        return cli_error(HostError('RDS700', 'Could not write the snapshot.'))


if __name__ == '__main__':
    raise SystemExit(main())
