#!/usr/bin/env python3
"""Check recorded change request approval and, optionally, recorded scope."""
import argparse
from dataclasses import dataclass, field
from datetime import date, datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Optional

import rds_graph
from rds_hosts import HostError, load_mapping
import validate


DEFAULT_PATTERN = r'\bCR-\d+\b'


def add_cr_source_arguments(parser, *, required=False):
    source = parser.add_mutually_exclusive_group(required=required)
    source.add_argument('--records', type=Path, help='standalone artefacts directory containing records/')
    source.add_argument('--snapshot', type=Path, help='normalised snapshot JSON')
    source.add_argument('--mapping', type=Path, help='Jira mapping for a live read')
    parser.add_argument('--roles', type=Path)
    parser.add_argument('--project', type=Path)
    parser.add_argument('--cr-pattern', default=DEFAULT_PATTERN)
    parser.add_argument('--require', choices=('authorised', 'approved'))
    parser.add_argument('--allow-uncited-merges', action='store_true')
LIMITATIONS = ('Structural and recorded status/history check only. It does not establish approval, '
               'who is authorised in the QMS, authenticated identity, signatures or test execution.')
CSV_COLUMNS = ('severity', 'code', 'object', 'message')
OID = re.compile(r'(?:[0-9a-f]{40}|[0-9a-f]{64})')
REPO = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+')


class ChangeInputError(ValueError):
    """The supplied input cannot be used for a check."""


class ChangeReadError(RuntimeError):
    """The change set could not be read completely."""


@dataclass
class Commit:
    oid: str
    message: str
    parents: int = 0
    at: Optional[datetime] = None
    records: set = field(default_factory=set)


def validate_options(args):
    if (args.roles is not None or args.project is not None) and args.records is None:
        raise ChangeInputError('--roles and --project need --records')
    try:
        re.compile(args.cr_pattern)
    except re.error:
        raise ChangeInputError('--cr-pattern must be a valid regular expression') from None


def load_source(args, *, jira_transport=None):
    if args.records is not None:
        path = args.records.resolve()
        if path.name == 'records' and not (path / 'records').is_dir():
            path = path.parent
        if not (path / 'records').is_dir():
            raise ChangeInputError('--records must name an artefacts directory containing records/')
        return rds_graph.load_records_dir(path, args.roles, args.project)
    if args.snapshot is not None:
        return rds_graph.load_snapshot(args.snapshot)
    if args.mapping is not None:
        from rds_jira import Jira, prepare_mapping
        mapping = prepare_mapping(load_mapping(args.mapping))
        value = Jira(jira_transport).snapshot(mapping)
        return rds_graph.RecordGraph(value['records'], {'kind': 'mapping', 'metadata': value['source']},
                                     {}, complete=value['complete'], gaps=value['gaps'])
    raise ChangeInputError('select one CR source: --records, --snapshot or --mapping')


def _command(command, runner, cwd):
    try:
        opts = {'cwd': cwd, 'capture_output': True, 'text': True, 'timeout': 30}
        if command[0] == 'git':
            opts['env'] = dict(os.environ, GIT_NO_LAZY_FETCH='1')
        result = runner(command, **opts)
        if result.returncode == 0:
            return result.stdout
    except (OSError, UnicodeError, subprocess.SubprocessError):
        pass
    # Host stderr and raw response bodies can contain credentials.
    raise ChangeReadError(f'{command[0]} could not read the change set')


def _git(args, runner, cwd):
    return _command(['git', '--no-replace-objects', '--literal-pathspecs', *args], runner, cwd)


def range_refs(value):
    parts = value.split('..')
    if len(parts) != 2 or any(not re.fullmatch(r'[^.\s-]\S*', part, flags=re.ASCII)
                               for part in parts):
        raise ChangeInputError('--range must be BASE..HEAD with two explicit revisions')
    return parts


def _record_at(oid, path, runner, cwd):
    # The path is from git, not used as an option or a shell expression.
    text = _git(['show', oid + ':' + path], runner, cwd)
    try:
        fm, _, _ = validate.split_frontmatter(text)
        fm = validate.parse(fm)
        name = Path(path).stem
        if isinstance(fm, dict) and fm.get('id') == name and isinstance(fm.get('type'), str):
            if re.fullmatch(re.escape(validate.TYPES.get(fm['type'], '')) + r'-\d+', name):
                return name
    except validate.YamlError:
        pass
    raise ChangeReadError('a changed Markdown file under records/ could not be identified as a record')


def _changed_records(commit, first_parent, prefix, runner, cwd):
    # Disable rename detection so both ends of a rename are assessed against the relevant tree.
    options = ['--name-status', '-z', '--no-renames', '--no-ext-diff']
    if first_parent:
        raw = _git(['diff-tree', '-r', *options, first_parent, commit, '--', prefix], runner, cwd)
    else:
        raw = _git(['diff-tree', '--root', '--no-commit-id', '-r', *options, commit, '--', prefix], runner, cwd)
    parts = raw.split('\0')[:-1] if raw else []
    if len(parts) % 2:
        raise ChangeReadError('git returned malformed changed paths')
    records = set()
    for status, path in zip(parts[::2], parts[1::2]):
        if path.startswith(prefix + '/') and path.endswith('.md'):
            revisions = {'A': (commit,), 'D': (first_parent,), 'M': (first_parent, commit),
                         'T': (first_parent, commit)}.get(status)
            if not revisions or not all(revisions):
                raise ChangeReadError('git returned an unsupported record-file change')
            records.update(_record_at(revision, path, runner, cwd) for revision in revisions)
    return records


def git_range(value, records_path=None, *, runner=subprocess.run, cwd=None):
    base, head = (_git(['rev-parse', '--verify', '--end-of-options', ref + '^{commit}'], runner, cwd).strip()
                  for ref in range_refs(value))
    if not OID.fullmatch(base) or not OID.fullmatch(head):
        raise ChangeReadError('git did not resolve the range to commits')
    if _git(['rev-parse', '--is-shallow-repository'], runner, cwd).strip() != 'false':
        raise ChangeReadError('cannot assess a shallow git history')
    top = Path(_git(['rev-parse', '--show-toplevel'], runner, cwd).rstrip('\n'))
    prefix = None
    if records_path is not None:
        try:
            prefix = (Path(records_path) / 'records').relative_to(top).as_posix()
        except ValueError:
            raise ChangeInputError('the records directory must be inside the git worktree for --range') from None
    raw = _git(['log', '--reverse', '--topo-order', '--no-notes', '--no-show-signature',
                '-z', '--format=%H%x00%P%x00%cI%x00%B', base + '..' + head, '--'], runner, top)
    parts = raw.split('\0')[:-1] if raw else []
    if len(parts) % 4:
        raise ChangeReadError('git returned malformed commit metadata')
    commits = []
    for oid, parents, at, message in zip(parts[::4], parts[1::4], parts[2::4], parts[3::4]):
        parents = parents.split()
        if not OID.fullmatch(oid) or not all(OID.fullmatch(parent) for parent in parents):
            raise ChangeReadError('git returned invalid commit identifiers')
        records = _changed_records(oid, parents[0] if parents else None, prefix, runner, top) if prefix else set()
        try:
            stamp = datetime.fromisoformat(at.replace('Z', '+00:00'))
            if stamp.tzinfo is None:
                raise ValueError
        except ValueError:
            raise ChangeReadError('git returned an invalid committer date') from None
        commits.append(Commit(oid, message, len(parents), stamp, records))
    if not commits:
        raise ChangeReadError('git range contains no commits to check')
    return commits


def _pr_text(pr, branch_key):
    values = (pr['title'], pr['body'], pr[branch_key])
    if not all(isinstance(value, str) for value in (values[0], values[2])):
        raise ValueError
    if values[1] is not None and not isinstance(values[1], str):
        raise ValueError
    return '\n'.join(value or '' for value in values)


def _github_parents(rows):
    if not isinstance(rows, list) or not all(OID.fullmatch(row['sha']) for row in rows):
        raise ValueError
    return len(rows)


def gh_pr(repo, number, *, runner=subprocess.run, cwd=None, is_cited=None):
    if not REPO.fullmatch(repo or '') or type(number) is not int or number < 1:
        raise ChangeInputError('--pr needs a positive number and --repo OWNER/NAME')
    fields = 'title,body,headRefName,commits'
    try:
        pr = json.loads(_command(['gh', 'pr', 'view', str(number), '--repo', repo, '--json', fields], runner, cwd))
        shared = _pr_text(pr, 'headRefName')
        commits = []
        if not isinstance(pr['commits'], list) or not pr['commits']:
            raise ValueError
        # This view does not report a total or pagination state for the commit connection.
        if len(pr['commits']) >= 100:
            raise ChangeReadError('cannot confirm completeness of a full GitHub commit page; use a git range')
        seen = set()
        for row in pr['commits']:
            oid = row['oid']
            message = '\n'.join((row['messageHeadline'], row['messageBody']))
            if not OID.fullmatch(oid) or oid in seen:
                raise ValueError
            seen.add(oid)
            parents = 0
            if is_cited is not None and not is_cited(shared) and not is_cited(message):
                info = json.loads(_command(['gh', 'api', '--method', 'GET', f'repos/{repo}/commits/{oid}'], runner, cwd))
                if info['sha'] != oid:
                    raise ValueError
                parents = _github_parents(info['parents'])
            commits.append(Commit(oid, message, parents))
    except (ValueError, KeyError, TypeError):
        raise ChangeReadError('GitHub returned incomplete or malformed pull request details') from None
    return shared, commits


def citations(graph, pattern):
    patterns = [re.compile(pattern)]
    metadata = graph.source.get('metadata', {})
    if metadata.get('host') == 'jira' and metadata.get('projects'):
        projects = '|'.join(re.escape(key) for key in metadata['projects'])
        patterns.append(re.compile(r'\b(?:' + projects + r')-\d+\b'))

    def find(text):
        return {match.group() for pattern in patterns for match in pattern.finditer(text) if match.group()}

    return find


def _approval_on(approval, local):
    if not isinstance(approval, dict) or not isinstance(approval.get('by'), str) or not approval['by'].strip():
        return None
    try:
        on = approval['on']
        if local and re.fullmatch(r'\d{4}-\d{2}-\d{2}', on):
            return date.fromisoformat(on)
        if not local:
            stamp = datetime.fromisoformat(on.replace('Z', '+00:00'))
            if stamp.tzinfo is not None:
                return stamp
    except (AttributeError, KeyError, TypeError, ValueError):
        pass
    return None


def _predicate(record, require, local, errors):
    approval = record.get('approval')
    data = record['fields'].get('change_request')
    changed = record['fields'].get('changed_after_approval')
    if not local and (record['stale'] or changed):
        return 'RDS805', 'content or links changed after recorded approval', approval
    if local and record['stale']:
        return 'RDS804', 'approval revision does not match the current record hash', approval
    if local and 'RDS217' in errors:
        return 'RDS808', 'declared approver or role is not permitted by the roles file for cr', approval
    if isinstance(data, dict) and not local:
        steps = data.get('approval_steps')
        if isinstance(steps, dict):
            approval = steps.get('proposal' if require == 'authorised' else 'request')
        else:
            approval = None
        approved = data.get('approved') is True
        if require == 'authorised' and (not approved or data.get('authorised') is not True
                                        or not _approval_on(approval, local)):
            return 'RDS803', 'implementation authorisation lacks recorded proposal approval or an authorised status', approval
    else:
        approved = record['status'] == 'approved'
        if require == 'authorised':
            return 'RDS803', 'source does not establish implementation authorisation', approval
    if not approved or errors or not _approval_on(approval, local):
        return 'RDS802', 'change request does not have a valid recorded approval', approval
    return None, None, approval


def unavailable(message, *, require=None):
    return {'status': 'hold', 'complete': False, 'require': require, 'crs': {}, 'changed_records': [],
            'findings': [dict(severity='error', code='RDS809', object='input', message=message)],
            'gaps': [], 'limitations': LIMITATIONS}


def check_cr(graph, *, explicit=(), commits=(), pr_text=None, pattern=DEFAULT_PATTERN, require=None,
             require_scope=False, allow_uncited_merges=False):
    """Evaluate one graph and change set without performing host or git reads."""
    local = graph.source.get('kind') == 'records'
    metadata = graph.source.get('metadata', {})
    if require is None:
        distinguishes = metadata.get('host') == 'jira' and (
            metadata.get('preset') == 'engineering-change' or any(
                isinstance(record['fields'].get('change_request'), dict)
                and 'authorised' in record['fields']['change_request'] for record in graph.records.values()))
        require = 'authorised' if distinguishes else 'approved'
    if not graph.complete:
        return dict(unavailable('record source is incomplete; absence cannot be assessed', require=require), gaps=graph.gaps)
    errors = {}
    for finding in graph.diagnostics:
        if finding['severity'] == 'error':
            errors.setdefault(finding['object'], set()).add(finding['code'])
    if any(code in {'RDS201', 'RDS203', 'RDS221', 'RDS401', 'RDS402', 'RDS403', 'RDS404'}
           for codes in errors.values() for code in codes):
        return unavailable('standalone record identities or roles could not be read reliably', require=require)

    findings = []

    def add(code, obj, message, severity='error'):
        findings.append(dict(severity=severity, code=code, object=obj, message=message))

    cite = citations(graph, pattern)
    shared = cite(pr_text or '')
    ids = set(explicit) | shared
    checked_commits = []
    for commit in commits:
        refs = cite(commit.message) | shared
        if not refs and allow_uncited_merges and commit.parents > 1:
            continue
        if not refs:
            add('RDS800', commit.oid, 'commit cites no change request')
        ids.update(refs)
        checked_commits.append(commit)
    if not ids and not findings and not checked_commits:
        add('RDS800', 'change set', 'no change request is cited')
    touched = [commit for commit in checked_commits if commit.records]
    first = min(touched, key=lambda commit: commit.at) if touched else None
    changed_records = {rid for commit in touched for rid in commit.records}
    scope = set()
    results = {}
    for rid in sorted(ids):
        record = graph.records.get(rid)
        if record is None or record['type'] != 'cr':
            add('RDS801', rid, 'cited change request was not found')
            continue
        code, message, approval = _predicate(record, require, local, errors.get(record['source'], ()) if local else ())
        affects = sorted(set(record['links'].get('affects', [])))
        results[rid] = {'affects': affects, 'approval': approval, 'meets_requirement': code is None}
        if code:
            add(code, rid, message)
            continue
        scope.update(affects)
        if local and first and _approval_on(approval, local) > first.at.date():
            early = [commit.oid for commit in touched if commit.at.date() < _approval_on(approval, local)]
            add('RDS806', rid, f"declared approval date {approval['on']} follows first controlled-record "
                f"commit {first.oid}; earlier commits: {', '.join(early)}", 'warning')
    if require_scope:
        for rid in sorted(changed_records - scope):
            add('RDS807', rid, 'changed record is outside the affects scope of the cited qualifying change requests')
    return {'status': 'hold' if any(f['severity'] == 'error' for f in findings) else 'pass',
            'complete': True, 'require': require, 'crs': results, 'changed_records': sorted(changed_records),
            'findings': findings, 'gaps': graph.gaps, 'limitations': LIMITATIONS}


def main(argv=None, *, runner=subprocess.run, jira_transport=None, cwd=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    check = sub.add_parser('check-cr', help=__doc__)
    add_cr_source_arguments(check, required=True)
    change = check.add_mutually_exclusive_group(required=True)
    change.add_argument('--range', dest='git_range', metavar='BASE..HEAD')
    change.add_argument('--pr', type=int)
    change.add_argument('--cr', nargs='+', metavar='ID')
    check.add_argument('--repo', metavar='OWNER/NAME')
    check.add_argument('--require-scope', action='store_true')
    check.add_argument('--json', action='store_true')
    check.add_argument('--csv', metavar='FILE')
    args = parser.parse_args(argv)
    try:
        validate_options(args)
        if (args.pr is None) != (args.repo is None) or (args.pr is not None and (
                args.pr < 1 or not REPO.fullmatch(args.repo))):
            raise ChangeInputError('--pr and --repo OWNER/NAME must be supplied together')
        if args.git_range is not None:
            range_refs(args.git_range)
        if args.require_scope and (args.git_range is None or args.records is None):
            raise ChangeInputError('--require-scope needs --range and --records to identify changed records')
        if args.json and args.csv == '-':
            raise ChangeInputError('--json and --csv - cannot share standard output')
        graph = load_source(args, jira_transport=jira_transport)
        commits, shared = (), None
        if args.git_range is not None:
            commits = git_range(args.git_range, graph.source.get('path'), runner=runner, cwd=cwd)
        elif args.pr is not None:
            shared, commits = gh_pr(args.repo, args.pr, runner=runner, cwd=cwd,
                                    is_cited=citations(graph, args.cr_pattern) if args.allow_uncited_merges else None)
        result = check_cr(graph, explicit=args.cr or (), commits=commits, pr_text=shared, pattern=args.cr_pattern,
                          require=args.require, require_scope=args.require_scope,
                          allow_uncited_merges=args.allow_uncited_merges)
    except ChangeInputError as exc:
        check.error(str(exc))
    except rds_graph.GraphError as exc:
        check.error(str(exc))
    except HostError as exc:
        if exc.code == 'RDS702':
            check.error(exc.detail)
        result = unavailable(exc.detail, require=args.require)
    except (ChangeReadError, OSError, UnicodeError) as exc:
        message = str(exc) if isinstance(exc, ChangeReadError) else 'standalone records could not be read'
        result = unavailable(message, require=args.require)
    if args.csv:
        try:
            rows = ([finding[column] for column in CSV_COLUMNS] for finding in result['findings'])
            rds_graph._write_csv(args.csv, CSV_COLUMNS, rows, False)
        except rds_graph.GraphError as exc:
            check.error(str(exc))
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        stream = sys.stderr if args.csv == '-' else sys.stdout
        for finding in result['findings']:
            print('{severity} {code} {object}: {message}'.format(**finding), file=stream)
        for gap in result['gaps']:
            print('{code}: {detail}'.format(**gap), file=stream)
        print(f"Change request check: {result['status']}\n{LIMITATIONS}", file=stream)
    return 0 if result['status'] == 'pass' else 1


if __name__ == '__main__':
    sys.exit(main())
