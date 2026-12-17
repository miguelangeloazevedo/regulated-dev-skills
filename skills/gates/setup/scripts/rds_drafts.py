"""Shared draft-field allowlist and write confirmation."""
from rds_hosts import BAD_SHAPE, HostError, expand_mapping, text

CEILING = 'The draft is not reviewed, approved or authorised. It does not establish execution or authenticated identity.'


def protected_fields(mapping):
    fields = set()
    names = {'content_fields', 'id_property', 'title_property', 'status_property',
             'status_field', 'approval_field', 'approver_field', 'approvers_field',
             'approved_by_field', 'approved_at_field', 'link_fields', 'link_field', 'relations'}

    def collect(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key in names:
                    if isinstance(child, str):
                        fields.add(child)
                    elif child is not None:
                        fields.update(text(item) for item in child)
                collect(child)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(mapping)
    register = mapping.get('document_register', {})
    fields.update(text(name) for name in register.get('fields', {}).values() if name is not None)
    for key in ('approval', 'requirement_level'):
        if mapping.get(key, {}).get('field'):
            fields.add(text(mapping[key]['field']))
    for role in mapping.get('roles', {}).values():
        fields.add(text(role['field']))
    return fields


def draft_values(mapping, host, values, field_allowed):
    mapping = expand_mapping(mapping, host)
    try:
        configured = mapping['draft_fields']
        if not isinstance(configured, dict) or not isinstance(values, dict) or not values:
            raise ValueError('Expected mapped draft fields and non-empty values')
        targets = {text(key): text(field) for key, field in configured.items()}
        extras = []
        if host == 'notion':
            if 'draft_state' in mapping:
                extras.append(text(mapping['draft_state']['field']))
                text(mapping['draft_state']['value'])
            if 'draft_fingerprint' in mapping:
                extras.append(text(mapping['draft_fingerprint']))
        fields = list(targets.values()) + extras
        blocked = protected_fields(mapping)
        if (len(set(fields)) != len(fields) or set(fields) & blocked
                or not all(field_allowed(field) for field in fields)
                or (host == 'jira' and any(not field_allowed(field) and field not in {
                    'summary', 'description', 'status', 'issuelinks', 'reporter', 'assignee', 'priority',
                    'resolution', 'issuetype', 'project', 'duedate', 'labels', 'creator', 'created', 'updated'
                } for field in blocked))):
            raise ValueError('Protected, ambiguous or duplicate draft target')
        if set(values) - targets.keys() or not all(isinstance(value, str) for value in values.values()):
            raise ValueError('Unmapped or non-text draft value')
        return mapping, {targets[key]: value for key, value in values.items()}
    except BAD_SHAPE:
        raise HostError('RDS728', 'Draft mapping or values are invalid, ambiguous or use protected fields.') from None


def verify_draft(result, read, matches):
    try:
        if matches(read()):
            return dict(result, written=True)
    except (HostError,) + BAD_SHAPE:
        pass
    raise HostError('RDS729', 'Draft write could not be verified at the target. Do not retry blindly.')
