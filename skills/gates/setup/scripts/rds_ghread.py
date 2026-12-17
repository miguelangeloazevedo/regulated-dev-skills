"""Read a GitHub tree or labelled issues without cloning a repository."""
import argparse
import base64
import binascii
from fnmatch import fnmatchcase
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unicodedata
from urllib.parse import quote, urlencode

from rds_graph import TYPES
from rds_hosts import (BAD_SHAPE, Findings, HostError, array, canonical, cli_error,
                       normal_record, print_gaps, revision, snapshot, text)

SITE = 'https://github.com'
MAX_BLOB = 1024 * 1024
CEILING = 'Visible structure only. This does not establish execution, approval or authenticated identity.'


def run_gh(args):
    env = dict(os.environ, GH_PROMPT_DISABLED='1', GH_NO_UPDATE_NOTIFIER='1')
    if not (env.get('GH_TOKEN') or env.get('GITHUB_TOKEN')):
        raise HostError('RDS709', 'GH_TOKEN or GITHUB_TOKEN')
    return subprocess.run(args, capture_output=True, check=True, timeout=120, env=env).stdout


def _get(endpoint, runner, *, paginate=False):
    args = ['gh', 'api', '--hostname', 'github.com', '--method', 'GET']
    if paginate:
        args.extend(('--paginate', '--slurp'))
    try:
        return json.loads(runner(args + [endpoint]))
    except (OSError, ValueError, TypeError, RecursionError, subprocess.SubprocessError):
        raise HostError('RDS730', 'GitHub command failed or returned invalid JSON.') from None


def _repository(value):
    if not isinstance(value, str) or not re.fullmatch(
            r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?/[A-Za-z0-9_.-]{1,100}', value):
        raise HostError('RDS735', 'Expected OWNER/REPO.')
    if value.split('/')[1] in ('.', '..'):
        raise HostError('RDS735', 'Expected OWNER/REPO.')
    return value


def default_branch(repo, runner=run_gh):
    try:
        return text(_get('repos/' + _repository(repo), runner)['default_branch'])
    except BAD_SHAPE:
        raise HostError('RDS731', 'GitHub did not supply the default branch.') from None


def _sha(value):
    if not re.fullmatch(r'[0-9a-f]{40}', value):
        raise ValueError('Expected object SHA')
    return value


def _safe_parts(path):
    parts = text(path).split('/')
    normal = [unicodedata.normalize('NFKC', part).casefold() for part in parts]
    if any(not part or part in ('.', '..', '.git') or part.endswith(('.', ' '))
           or re.search(r'[\x00-\x1f\x7f\\/:*?"<>|]', part)
           or re.fullmatch(r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?', part)
           for part in normal):
        raise HostError('RDS733', 'A selected Git tree path is unsafe for local materialisation.')
    return parts, tuple(normal)


def _selected_nodes(tree, patterns):
    nodes, prefixes = {}, {}
    for node in tree:
        path = text(node['path'])
        if node['type'] == 'tree' or (patterns and not any(fnmatchcase(path, glob) for glob in patterns)):
            continue
        parts, folded = _safe_parts(path)
        if node['type'] != 'blob' or node['mode'] not in ('100644', '100755') or folded in nodes:
            raise HostError('RDS733', 'Selected Git tree entries include non-regular files or colliding paths.')
        for depth in range(1, len(parts)):
            prefix = '/'.join(parts[:depth])
            if prefixes.setdefault(folded[:depth], prefix) != prefix:
                raise HostError('RDS733', 'Selected Git tree directories collide on a local filesystem.')
        size = node['size']
        if type(size) is not int or not 0 <= size <= MAX_BLOB:
            raise HostError('RDS732', 'A selected Git blob has a missing, invalid or oversized length.')
        nodes[folded] = (parts, _sha(node['sha']), size)
    if nodes.keys() & prefixes.keys():
        raise HostError('RDS733', 'A selected Git path is both a file and a directory.')
    return [nodes[key] for key in sorted(nodes)]


def _blob(repo, sha, size, runner):
    value = _get(f'repos/{repo}/git/blobs/{sha}', runner)
    try:
        if value['sha'] != sha or type(value['size']) is not int or value['size'] != size or value['encoding'] != 'base64':
            raise ValueError('Unexpected blob metadata')
        encoded = value['content']
        if not isinstance(encoded, str) or len(encoded) > 2 * MAX_BLOB:
            raise ValueError('Oversized encoding')
        data = base64.b64decode(encoded.replace('\n', '').replace('\r', ''), validate=True)
        if len(data) != size:
            raise ValueError('Blob length differs')
        return data
    except (binascii.Error,) + BAD_SHAPE:
        raise HostError('RDS732', 'A selected Git blob has invalid content, encoding or length.') from None


def _output_directory(root):
    if (any(path.is_symlink() for path in (root, *root.parents)) or '..' in root.parts
            or (root.exists() and (not root.is_dir() or any(root.iterdir())))):
        raise HostError('RDS733', 'Materialisation requires a new or empty non-symbolic output directory.')


def materialise(target, out, include=(), runner=run_gh):
    repo, separator, ref = target.partition('@')
    _repository(repo)
    if separator and (not ref or ref in ('.', '..') or any(ord(char) < 32 or ord(char) == 127 for char in ref)):
        raise HostError('RDS735', 'Expected a non-empty Git ref after @.')
    root = Path(out).absolute()
    read, paths, tree_sha = Findings(), [], None
    try:
        _output_directory(root)
    except OSError:
        raise HostError('RDS733', 'Could not inspect the output directory.') from None
    try:
        if not separator:
            ref = default_branch(repo, runner)
        if ref in ('.', '..'):
            raise HostError('RDS731', 'GitHub supplied an invalid branch.')
        value = _get(f'repos/{repo}/git/trees/{quote(ref, safe="")}?recursive=1', runner)
        if value['truncated'] is not False:
            raise HostError('RDS731', 'GitHub did not supply a complete recursive tree.')
        tree_sha = _sha(value['sha'])
        selected = _selected_nodes(array(value['tree']), include)
        root.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.rds-tree-', dir=root.parent) as directory:
            staging = Path(directory)
            for parts, sha, size in selected:
                data = _blob(repo, sha, size, runner)
                path = staging.joinpath(*parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open('xb') as handle:
                    handle.write(data)
            _output_directory(root)
            staging.replace(root)
        paths = ['/'.join(parts) for parts, _, _ in selected]
    except HostError as error:
        read.failed(repo, error)
    except BAD_SHAPE:
        read.add('RDS731', repo, 'GitHub tree data is missing or malformed.')
    except OSError:
        read.add('RDS733', repo, 'Could not materialise the selected files.')
    return {'repo': repo, 'ref': ref or None, 'tree_sha': tree_sha, 'out': str(root), 'paths': paths,
            'complete': read.complete, 'gaps': read.gaps, 'ceiling': CEILING}


def issues(repo, label, out, record_type='req', runner=run_gh):
    _repository(repo)
    if (not isinstance(label, str) or not label.strip() or ',' in label
            or any(ord(char) < 32 or ord(char) == 127 for char in label) or record_type not in TYPES):
        raise HostError('RDS735', 'Supply one GitHub label and a known record type.')
    query = urlencode({'state': 'all', 'labels': label, 'per_page': 100})
    read, records, seen = Findings(), [], set()
    try:
        pages = array(_get(f'repos/{repo}/issues?{query}', runner, paginate=True))
        if not pages:
            raise ValueError('Missing issue pages')
        for raw in pages:
            for item in array(raw):
                try:
                    number, state = item['number'], item['state']
                    if type(number) is not int or number < 1 or number in seen or state not in ('open', 'closed'):
                        raise ValueError('Malformed or repeated issue')
                    seen.add(number)
                    if 'pull_request' in item:
                        continue
                    title, body = text(item['title']), item['body']
                    if body is not None and not isinstance(body, str):
                        raise ValueError('Invalid issue body')
                    record = normal_record(f'{repo}#{number}', record_type, title, 'unknown', state, 'github',
                                           f'{SITE}/{repo}/issues/{number}', number=number)
                    record['fields']['body'] = body
                    record['revision'] = revision(dict(record['fields'], title=title), {})
                    records.append(record)
                except BAD_SHAPE:
                    read.add('RDS734', repo, 'Malformed or repeated GitHub issue; record not exported.')
    except HostError as error:
        read.failed(repo, error)
    except BAD_SHAPE:
        read.add('RDS734', repo, 'GitHub issue pagination did not yield complete page data.')
    result = snapshot({'labels': {label: record_type}}, 'github', SITE, read, records, repository=repo,
                      label=label, approval_evidence_level=0, ceiling=CEILING)
    try:
        with Path(out).open('xb') as handle:
            handle.write(canonical(result) + b'\n')
    except OSError:
        raise HostError('RDS733', 'Could not create the issue snapshot file.') from None
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    tree = sub.add_parser('materialise')
    tree.add_argument('repository', metavar='OWNER/REPO[@REF]')
    tree.add_argument('--out', required=True)
    tree.add_argument('--include', action='append', default=[])
    issue = sub.add_parser('issues')
    issue.add_argument('repository', metavar='OWNER/REPO')
    issue.add_argument('--label', required=True)
    issue.add_argument('--type', default='req')
    issue.add_argument('--out', required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'materialise':
            result = materialise(args.repository, args.out, args.include)
            print(json.dumps(result, sort_keys=True))
        else:
            result = issues(args.repository, args.label, args.out, args.type)
            print(json.dumps({'complete': result['complete'], 'records': len(result['records']),
                              'ceiling': CEILING}, sort_keys=True))
        print_gaps(result['gaps'])
        return int(not result['complete'])
    except HostError as error:
        return cli_error(error)


if __name__ == '__main__':
    raise SystemExit(main())
