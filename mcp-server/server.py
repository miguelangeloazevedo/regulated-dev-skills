#!/usr/bin/env python3
"""Opt-in stdio adapter for the regulated development tools."""
import argparse
import asyncio
from contextlib import redirect_stderr, redirect_stdout
from contextvars import ContextVar
from functools import wraps
import inspect
from io import StringIO
import json
from pathlib import Path
import os
import re
import subprocess
import sys
from threading import Lock
from types import SimpleNamespace
from typing import Annotated, Any, Literal, get_args
from urllib.parse import unquote, urlsplit

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import InputRequiredResult, ListRootsRequest, ListRootsResult, ToolAnnotations
from mcp_types.version import MODERN_PROTOCOL_VERSIONS
from pydantic import Field, StrictBool

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'tools'))
import rds_assurance
import rds_audit
import rds_change
import rds_ghread
import rds_graph
import rds_hosts
import rds_impact
import rds_jira
import rds_notes
import rds_notion
import rds_testscan
import validate
from rds_register import baseline_path
from rds_yaml import parse, split_frontmatter

CAPTURE_LOCK = Lock()
# Both sets must authorise each path; an advertised empty set authorises none.
SCOPES = ContextVar('rds_root_scopes')
CEILING = ['This operation does not establish test execution, approval or authenticated identity.']
CREDENTIALS = ('RDS_JIRA_EMAIL', 'RDS_JIRA_API_TOKEN', 'RDS_JIRA_BEARER', 'RDS_NOTION_TOKEN',
               'GH_TOKEN', 'GITHUB_TOKEN', 'GH_ENTERPRISE_TOKEN', 'GITHUB_ENTERPRISE_TOKEN')


def redact(text):
    values = {os.environ[key] for key in CREDENTIALS if os.environ.get(key)}
    for value in sorted(values, key=len, reverse=True):
        text = text.replace(value, '[redacted]')
    return text


def scope_error():
    return ToolError('RDS960: A path or its resolved target is outside the authorised roots.')


def within(path, *, tree=False):
    try:
        resolved = path.resolve()
        for roots in SCOPES.get():
            if not any(resolved.is_relative_to(root) for root in roots):
                raise scope_error()
        if tree and resolved.is_dir():
            # Nested symlink directories can hide another hop in a library's traversal.
            # Reject them rather than allowing traversal rules to differ by tool.
            def failed(exc):
                raise exc

            for base, dirs, files in os.walk(resolved, followlinks=False, onerror=failed):
                for name in dirs + files:
                    child = Path(base, name)
                    if child.is_symlink():
                        within(child)
                        if name in dirs:
                            raise scope_error()
        return resolved
    except (OSError, RuntimeError, ValueError):
        raise scope_error() from None


async def root_scopes(context, configured):
    capabilities = context.client_capabilities
    if capabilities is None or capabilities.roots is None:
        return (configured,)
    try:
        if context.protocol_version in MODERN_PROTOCOL_VERSIONS:
            if context.input_responses is None:
                return InputRequiredResult(input_requests={'roots': ListRootsRequest()})
            response = context.input_responses.get('roots')
            if not isinstance(response, ListRootsResult):
                raise ValueError
        else:
            response = await context.session.list_roots()
        paths = []
        for item in response.roots:
            uri = urlsplit(str(item.uri))
            path = Path(unquote(uri.path, errors='strict'))
            if (uri.scheme != 'file' or uri.netloc not in ('', 'localhost') or
                    uri.query or uri.fragment or not path.is_absolute()):
                raise ValueError
            paths.append(path.resolve(strict=True))
        if not all(path.is_dir() for path in paths):
            raise ValueError
        return configured, tuple(paths)
    except Exception:
        raise scope_error() from None


def invalid():
    return ToolError('RDS961: Invalid inputs or the operation could not produce a usable result.')


def fresh(path):
    if path.exists() or path.is_symlink():
        raise ToolError('RDS962: Refusing to overwrite an existing output.')


def execute(function, paths, outputs, args):
    with CAPTURE_LOCK, redirect_stdout(StringIO()), redirect_stderr(StringIO()):
        state = validate.errors, validate.warnings, validate.RELEASE_MODE
        validate.errors, validate.warnings, validate.RELEASE_MODE = [], [], False
        try:
            for key in paths:
                if args.get(key) is not None:
                    path = args[key]
                    args[key] = within(path, tree=key not in outputs)
                    if key in outputs and path.is_symlink():
                        raise scope_error()
                    if key in ('csv', 'csv_links'):
                        fresh(args[key])
            result = function(**args)
            if 'ceiling' not in result:
                result.setdefault('limitations', CEILING)
            # Do not silently redact signed/fingerprinted outputs: they must remain exact.
            result_json = json.dumps(result, ensure_ascii=False)
            if redact(result_json) != result_json:
                raise invalid()
            return result
        except ToolError:
            raise
        except rds_hosts.HostError as exc:
            raise ToolError(redact(f'{exc.code}: {exc.detail}')) from None
        except rds_graph.GraphError as exc:
            raise ToolError(redact(f'{exc.diagnostic["code"]}: {exc.diagnostic["message"]}')) from None
        except (SystemExit, Exception):
            # CLI diagnostics and unexpected exception text can carry headers or local data.
            raise invalid() from None
        finally:
            validate.errors, validate.warnings, validate.RELEASE_MODE = state


def cli_json(main, args):
    output = StringIO()
    with redirect_stdout(output):
        main(args)
    value = json.loads(output.getvalue())
    if not isinstance(value, dict):
        raise invalid()
    return value


def options(**values):
    result = []
    for name, value in values.items():
        flag = '--' + name.replace('_', '-')
        if value is True:
            result.append(flag)
        elif value is not None and value is not False:
            result.extend(f'{flag}={item}' for item in (value if isinstance(value, list) else [value]))
    return result


def graph_source(records, snapshot, roles, project):
    if (records is None) == (snapshot is None) or snapshot and (roles or project):
        raise invalid()
    return (rds_graph.load_snapshot(snapshot) if snapshot else
            rds_graph.load_records_dir(records, roles, project))


def validation():
    def diagnostics(rows):
        return [dict(code=code, object=obj, message=message) for code, obj, message in sorted(set(rows))]
    return dict(ok=not validate.errors, errors=diagnostics(validate.errors), warnings=diagnostics(validate.warnings))


def git_scope(directory):
    # Do not discover a repository above the effective root. Git's own metadata and
    # configuration (including linked worktree metadata) are trusted checkout inputs.
    start = within(directory)
    for candidate in (start, *start.parents):
        try:
            within(candidate)
        except ToolError:
            break
        if (candidate / '.git').exists():
            within(candidate / '.git')
            return True
    if any((candidate / '.git').exists() for candidate in start.parents):
        raise scope_error()
    return False


def add_catalogue(server):
    def prompt_body(body, hint):
        if not hint:
            def render() -> str:
                return body
        else:
            def render(arguments: Annotated[str, Field(description=hint)] = '') -> str:
                return body + ('\n\nArguments: ' + arguments if arguments else '')
        return render

    def resource_body(path):
        def read() -> str:
            return path.read_text(encoding='utf-8')
        return read

    for path in sorted(REPO.glob('skills/*/*/SKILL.md')):
        header, body, _ = split_frontmatter(path.read_text(encoding='utf-8'))
        meta = parse(header)
        server.prompt(name=meta['name'], description=meta['description'])(
            prompt_body(body, meta.get('argument-hint')))
    for path in sorted(REPO.glob('spec/*.md')):
        server.resource(f'rds://spec/{path.name}', name=path.name, mime_type='text/markdown')(resource_body(path))
    for path in sorted(REPO.glob('presets/*/*.json')):
        server.resource(f'rds://presets/{path.parent.name}/{path.name}',
                        name=f'{path.parent.name}/{path.name}', mime_type='application/json')(resource_body(path))


def build_server(roots, *, jira_transport=None, notion_transport=None, gh_runner=None, git_runner=subprocess.run):
    """Construct the server; optional transports/runners are in-process test hooks only."""
    configured = tuple(Path(root).resolve(strict=True) for root in roots)
    if not configured or not all(path.is_dir() for path in configured):
        raise ValueError('At least one existing directory must be configured as a root.')
    server = MCPServer('regulated-dev-skills')
    gh = gh_runner or rds_ghread.run_gh

    def audit_runner(args):
        if args[0] == 'gh' and gh_runner is not None:
            return gh_runner(args)
        if args[0] == 'git' and git_runner is not subprocess.run:
            response = git_runner(args, capture_output=True)
            if response.returncode:
                raise ValueError('Git read failed.')
            return response.stdout
        return rds_audit.run_command(args)

    def tool(*, writes=(), host=False, mutates=False, destructive=False, idempotent=True):
        def register(function):
            signature = inspect.signature(function)
            paths = [name for name, parameter in signature.parameters.items()
                     if parameter.annotation is Path or Path in get_args(parameter.annotation)]

            @wraps(function)
            async def wrapped(*, ctx, **kwargs):
                scopes = await root_scopes(ctx, configured) if paths or mutates else (configured,)
                if isinstance(scopes, InputRequiredResult):
                    return scopes
                token = SCOPES.set(scopes)
                try:
                    return await asyncio.to_thread(execute, function, paths, writes, kwargs)
                finally:
                    SCOPES.reset(token)

            ctx_arg = inspect.Parameter('ctx', inspect.Parameter.KEYWORD_ONLY, annotation=Context)
            output_type = dict[str, Any] | InputRequiredResult
            wrapped.__signature__ = signature.replace(parameters=[*signature.parameters.values(), ctx_arg],
                                                      return_annotation=output_type)
            wrapped.__annotations__ = {**function.__annotations__, 'ctx': Context, 'return': output_type}
            server.add_tool(wrapped, annotations=ToolAnnotations(
                read_only_hint=not (writes or mutates), destructive_hint=destructive,
                idempotent_hint=idempotent, open_world_hint=host))
            return function
        return register

    @tool()
    def validate_repo(root: Path) -> dict:
        """Validate skill, specification and repository structure in the given checkout."""
        validate.check_repo(str(root))
        return validation()

    @tool()
    def validate_records(records: Path, roles: Path | None = None, project: Path | None = None,
                         mode: Literal['report', 'release'] = 'report', baseline: str | None = None) -> dict:
        """Validate standalone records and report structural coverage or release blockers."""
        if baseline is not None and (mode != 'release' or not baseline or baseline.startswith('-')):
            raise invalid()
        if baseline:
            git_scope((project or records).parent)
        directory = str(records)
        recs, children, stale = validate.check_records(directory, roles, project, directory)
        coverage = validate.coverage_report(recs, children, stale)
        if mode == 'release':
            validate.RELEASE_MODE = True
            validate.release_gate(recs, coverage, project, directory, baseline)
        return dict(validation(), coverage=coverage, mode=mode)

    @tool()
    def record_hash(path: Path) -> dict:
        """Compute the revision hash used by standalone record approvals."""
        return {'hash': validate.revision_hash(validate.read(path))}

    @tool(writes=('csv', 'csv_links'))
    def trace_report(records: Path | None = None, snapshot: Path | None = None,
                     roles: Path | None = None, project: Path | None = None,
                     profile: Literal['standalone', 'design-control'] = 'standalone',
                     scan_tests: Path | None = None, scan_include: list[str] | None = None,
                     scan_exclude: list[str] | None = None, csv: Path | None = None,
                     csv_links: Path | None = None, csv_excel: bool = False) -> dict:
        """Report structural trace coverage with optional static test scanning and CSV export."""
        return cli_json(rds_graph.main, ['report', '--json', *options(**locals())])

    @tool(writes=('csv',))
    def scan_test_code(root: Path, records: Path | None = None, snapshot: Path | None = None,
                       roles: Path | None = None, project: Path | None = None,
                       include: list[str] | None = None, exclude: list[str] | None = None,
                       id_pattern: list[str] | None = None, list_unreferenced: bool = False,
                       csv: Path | None = None, csv_excel: bool = False) -> dict:
        """Find static test references to records without running project code."""
        return cli_json(rds_testscan.main, ['scan', '--json', *options(**locals())])

    @tool()
    def check_change_request(records: Path | None = None, snapshot: Path | None = None,
                             roles: Path | None = None, project: Path | None = None,
                             cr: list[str] | None = None, git_range: str | None = None,
                             repo: Path | None = None, cr_pattern: str = rds_change.DEFAULT_PATTERN,
                             require: Literal['authorised', 'approved'] | None = None,
                             require_scope: bool = False, allow_uncited_merges: bool = False) -> dict:
        """Check change-request records cited explicitly or by a local Git range."""
        if bool(cr) == bool(git_range) or bool(repo) != bool(git_range):
            raise invalid()
        if require_scope and not (git_range and records):
            raise invalid()
        if git_range and not git_scope(repo):
            raise invalid()
        args = SimpleNamespace(records=records, snapshot=snapshot, roles=roles, project=project,
                               mapping=None, cr_pattern=cr_pattern)
        rds_change.validate_options(args)
        graph = graph_source(records, snapshot, roles, project)
        commits = (rds_change.git_range(git_range, graph.source.get('path'), runner=git_runner, cwd=repo)
                   if git_range else ())
        return rds_change.check_cr(graph, explicit=cr or (), commits=commits, pattern=cr_pattern,
                                   require=require, require_scope=require_scope, allow_uncited_merges=allow_uncited_merges)

    def analyse(records, snapshot, roles, project, changed, cr, depth, code_map, scan_tests, git_range, repo):
        if (records is None) == (snapshot is None) or (git_range and (repo is None or not git_scope(repo))):
            raise invalid()
        args = SimpleNamespace(range=git_range, records=changed or [], records_dir=records, snapshot=snapshot,
                               roles=roles, project=project, cr=cr, depth=depth, code_map=code_map,
                               scan_tests=scan_tests, repo_root=repo)
        return rds_impact.analyse(args, runner=git_runner)[0]

    @tool()
    def impact_analyse(records: Path | None = None, snapshot: Path | None = None,
                       roles: Path | None = None, project: Path | None = None, changed: list[str] | None = None,
                       cr: str | None = None, depth: int | None = None, code_map: Path | None = None,
                       scan_tests: Path | None = None, git_range: str | None = None, repo: Path | None = None) -> dict:
        """Analyse change impact and return the report, note Markdown and analysis fingerprint."""
        report = analyse(records, snapshot, roles, project, changed, cr, depth, code_map, scan_tests, git_range, repo)
        return dict(report=report, markdown=rds_impact.render_note(report), fingerprint=report['fingerprint'])

    @tool(host=True, mutates=True, destructive=True, idempotent=False)
    def impact_write(target: str, fingerprint: str | None = None, write: StrictBool = False,
                     mapping: Path | None = None, records: Path | None = None, snapshot: Path | None = None,
                     roles: Path | None = None, project: Path | None = None, changed: list[str] | None = None,
                     cr: str | None = None, depth: int | None = None, code_map: Path | None = None,
                     scan_tests: Path | None = None, git_range: str | None = None, repo: Path | None = None) -> dict:
        """Preview an exact impact note or apply it with its matching dry-run fingerprint."""
        kind, obj = rds_notes.parse_target(target)
        if kind == 'file':
            target = f'file:{within(Path(obj))}'
        report = analyse(records, snapshot, roles, project, changed, cr, depth, code_map, scan_tests, git_range, repo)
        transport = jira_transport if kind.startswith('jira') else notion_transport
        args = dict(transport=transport, runner=gh, mapping=mapping)
        preview = rds_notes.write_note(target, report, **args)
        if not write:
            return preview
        rds_notes.verify_preview(preview['site'], preview['object'], preview['body'], True, fingerprint)
        if redact(json.dumps(preview, ensure_ascii=False)) != json.dumps(preview, ensure_ascii=False):
            raise invalid()
        if kind == 'file':
            note, data = map(Path, preview['files'])
            if any(path.is_symlink() for path in (note, data)):
                raise scope_error()
            body = preview['body']
            if (note.is_file() and data.is_file() and note.read_bytes() == body['markdown'].encode('utf-8')
                    and data.read_bytes() == rds_hosts.canonical(body['report']) + b'\n'):
                return dict(preview, deduplicated=True)
        return rds_notes.write_note(target, report, write=True, fingerprint=fingerprint, **args)

    @tool()
    def audit_check(repo: Path | None = None, branch: str | None = None, records: Path | None = None,
                    roles: Path | None = None, bundle: Path | None = None, checks: str | None = None,
                    working_hours: str | None = None, tz: str | None = None, declared_date_tolerance: int = 7,
                    reason_window: int = 30, automation_actors: Path | None = None,
                    cr_pattern: str | None = None, generic_reasons: Path | None = None) -> dict:
        """Check audit evidence from local Git, standalone records or a captured bundle."""
        if bool(bundle) == bool(repo or records) or branch and not repo or roles and not records:
            raise invalid()
        if repo and not git_scope(repo):
            raise invalid()
        settings = dict(checks=checks, working_hours=working_hours, tz=tz,
                        declared_date_tolerance=declared_date_tolerance, reason_window=reason_window,
                        automation_actors=rds_audit.list_file(automation_actors), cr_pattern=cr_pattern,
                        generic_reasons=rds_audit.list_file(generic_reasons) if generic_reasons else None)
        return (rds_audit.check_bundle(bundle, **settings) if bundle else
                rds_audit.check(rds_audit.collect(dict(repo=repo, branch=branch, records=records, roles=roles),
                                                runner=audit_runner), **settings))

    @tool()
    def audit_verify(directory: Path, chain: bool = False) -> dict:
        """Verify local audit bundle bytes and optionally their sibling chain."""
        if chain:
            within(directory.parent)
        return rds_audit.verify(directory, chain=chain)

    @tool()
    def review_event_sequence(path: Path, object_id: str) -> dict:
        """Review the structure, timestamps and order of local audit events for one object."""
        data = path.read_bytes()
        try:
            events = json.loads(data)
        except json.JSONDecodeError:
            events = list(rds_audit.json_stream(data))
        if isinstance(events, dict):
            events = [events]
        return rds_audit.review_events(events, object_id)

    @tool()
    def assurance_validate(root: Path) -> dict:
        """Validate assurance declarations structurally without testing host authorisation."""
        return cli_json(rds_assurance.main, ['validate', f'--root={root}'])

    @tool(host=True)
    def jira_discover(mapping: Path | None = None, projects: list[str] | None = None) -> dict:
        """Discover visible Jira configuration for the selected projects."""
        if mapping is not None and projects is not None:
            raise invalid()
        if mapping or projects:
            raw = rds_hosts.load_mapping(mapping) if mapping else {'projects': projects}
            projects = rds_jira.prepare_mapping(raw, discover=True)['projects']
        return rds_jira.Jira(jira_transport).discover(projects or [])

    @tool(host=True)
    def jira_check_mapping(mapping: Path) -> dict:
        """Check a Jira mapping against visible host configuration."""
        resolved, gaps = rds_jira.Jira(jira_transport).check_mapping(
            rds_jira.prepare_mapping(rds_hosts.load_mapping(mapping)))
        return dict(complete=not any(gap['code'] != 'RDS705' for gap in gaps), gaps=gaps,
                    resolved={key: value for key, value in resolved.items() if key != 'status_names'})

    def snapshot_files(out, getter):
        names = ('snapshot.json', 'MANIFEST.sha256')
        for name in names:
            fresh(out / name)
        value = getter()
        rds_hosts.write_snapshot(value, out)
        return dict(value, files=[str(out / name) for name in names])

    @tool(host=True, writes=('out',))
    def jira_snapshot(mapping: Path, out: Path, with_events: bool = False) -> dict:
        """Read Jira records and optionally events into a new local snapshot."""
        return snapshot_files(out, lambda: rds_jira.Jira(jira_transport).snapshot(
            rds_jira.prepare_mapping(rds_hosts.load_mapping(mapping)), with_events=with_events))

    @tool(host=True)
    def notion_check_mapping(mapping: Path) -> dict:
        """Check a Notion mapping against visible host configuration."""
        gaps = rds_notion.Notion(notion_transport).check_mapping(
            rds_notion.prepare_mapping(rds_hosts.load_mapping(mapping)))
        return dict(complete=not gaps, gaps=gaps)

    @tool(host=True, writes=('out',))
    def notion_snapshot(mapping: Path, out: Path) -> dict:
        """Read mapped Notion records into a new local snapshot."""
        return snapshot_files(out, lambda: rds_notion.Notion(notion_transport).snapshot(
            rds_notion.prepare_mapping(rds_hosts.load_mapping(mapping))))

    @tool(host=True)
    def notion_page_activity(page_id: str) -> dict:
        """Read the page activity metadata visible through Notion."""
        return rds_notion.page_activity(page_id, notion_transport)

    @tool(host=True)
    def notion_page_fingerprint(page_id: str, expected_last_edit: str | None = None) -> dict:
        """Fingerprint visible Notion page content without asserting approval."""
        return rds_notion.fingerprint(page_id, notion_transport, expected_last_edit=expected_last_edit)

    @tool(host=True, writes=('out',))
    def notion_baseline(page_id: str, document: str, revision: str, out: Path) -> dict:
        """Capture a Notion page fingerprint in a new local baseline file."""
        fresh(baseline_path(out, document, revision, 'page'))
        return dict(rds_notion.baseline(page_id, document, revision, out, notion_transport),
                    ceiling=rds_notion.REGISTER_CEILING)

    @tool(host=True)
    def jira_check_register(mapping: Path, baselines: Path | None = None) -> dict:
        """Check the live Jira document register against optional local baselines."""
        return rds_jira.check_register(rds_hosts.load_mapping(mapping), jira_transport, baselines=baselines)

    @tool(host=True)
    def notion_check_register(mapping: Path, baselines: Path | None = None) -> dict:
        """Check the live Notion document register against optional local baselines."""
        return rds_notion.check_register(rds_hosts.load_mapping(mapping), notion_transport, baselines=baselines)

    @tool(host=True)
    def check_document_register(host: Literal['jira', 'notion'], mapping: Path, baselines: Path) -> dict:
        """Compare a live document register to local baselines using its Jira or Notion mapping."""
        operation = jira_check_register if host == 'jira' else notion_check_register
        return operation(mapping, baselines)

    @tool(host=True, writes=('out',))
    def github_materialise(repository: str, out: Path, include: list[str] | None = None) -> dict:
        """Read a GitHub tree and materialise selected regular files into a local directory."""
        within(out.parent)
        return rds_ghread.materialise(repository, out, include or (), gh)

    @tool(host=True, writes=('out',))
    def github_issue_snapshot(repository: str, label: str, out: Path, record_type: str = 'req') -> dict:
        """Read labelled GitHub issues into a new structural snapshot file."""
        fresh(out)
        return rds_ghread.issues(repository, label, out, record_type, gh)

    @tool(host=True)
    def github_pr_history(pull_request: str) -> dict:
        """Read the visible GitHub pull request timeline through the audit source."""
        trail = rds_audit.collect(dict(github_pr=pull_request), runner=audit_runner)
        result = rds_audit.check(trail)
        return dict(result, sources=trail.sources, events=trail.events)

    @tool(host=True, writes=('out',))
    def audit_capture(out: Path, previous: Path | None = None, repo: Path | None = None,
                      branch: str | None = None, records: Path | None = None, roles: Path | None = None,
                      github_pr: str | None = None, jira_snapshot: Path | None = None,
                      jira_mapping: Path | None = None, notion_snapshot: Path | None = None) -> dict:
        """Capture selected audit sources in a new manifest-bound evidence bundle."""
        fresh(out)
        if (not any((repo, records, github_pr, jira_snapshot, jira_mapping, notion_snapshot)) or
                (jira_snapshot and jira_mapping) or (branch and not repo) or (roles and not records)):
            raise invalid()
        if repo and not git_scope(repo):
            raise invalid()
        source = dict(repo=repo, branch=branch, records=records, roles=roles, github_pr=github_pr,
                      jira_snapshot=jira_snapshot, jira_mapping=jira_mapping, notion_snapshot=notion_snapshot)
        trail = rds_audit.collect(source, runner=audit_runner, transport=jira_transport)
        digest = rds_audit.capture(trail, out, previous=previous)
        return dict(digest=digest, complete=all(meta['complete'] for meta in trail.sources.values()),
                    limitations=rds_audit.LIMITATIONS)

    @tool(writes=('out',))
    def audit_review_record(bundle: Path, out: Path) -> dict:
        """Write a new blank audit review form for a verified bundle."""
        fresh(out)
        rds_audit.review_record(bundle, out)
        return dict(written=True, file=str(out), limitations=rds_audit.LIMITATIONS)

    add_catalogue(server)
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', action='append', required=True, type=Path)
    args = parser.parse_args()
    try:
        server = build_server(args.root)
    except (OSError, ValueError):
        parser.error('Each --root must be an existing directory.')
    server.run(transport='stdio')


if __name__ == '__main__':
    main()
