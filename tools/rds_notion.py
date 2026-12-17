"""Read Notion data sources and mapped page properties."""
import argparse
import json
import re
from urllib.parse import quote, unquote, urlencode

from rds_hosts import (BAD_SHAPE, Client, Findings, HostError, array, cli_error,
                       comment_preview, credential, cursor_pages, expand_mapping,
                       load_mapping, normal_record, print_gaps, revision,
                       snapshot, text, write_snapshot)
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
    args = parser.parse_args(argv)
    try:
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
