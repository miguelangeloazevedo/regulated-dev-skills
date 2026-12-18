"""Read Xray Cloud test runs by Jira execution issue id."""
import os
from urllib.parse import urlsplit

from rds_hosts import BAD_SHAPE, Client, HostError, array, credential, text

RUN_LIMIT = 100
# 99 executions plus 99 * 100 runs is 9,999 requested items.
BATCH_LIMIT = 99
RUNS = '''total start limit results {
  status { name final }
  finishedOn
  test { jira(fields: ["key"]) }
}'''
BATCH = '''query ($ids: [String], $limit: Int!, $start: Int!, $runLimit: Int!) {
  getTestExecutions(issueIds: $ids, limit: $limit, start: $start) {
    total start limit results { issueId testRuns(limit: $runLimit, start: 0) { %s } }
  }
}''' % RUNS
CONTINUE = '''query ($id: String, $start: Int!, $runLimit: Int!) {
  getTestExecution(issueId: $id) {
    issueId testRuns(limit: $runLimit, start: $start) { %s }
  }
}''' % RUNS
PROBE = '''query ($limit: Int!) {
  getTestExecutions(limit: $limit, start: 0) { total start limit results { issueId } }
}'''


def endpoint(url, *, origin_only=False):
    try:
        value = urlsplit(url)
        origin = value.scheme + '://' + value.netloc
        if (value.scheme != 'https' or not value.hostname or '@' in value.netloc
                or value.fragment or value.path.startswith('//')
                or (origin_only and (value.path not in ('', '/') or value.query))
                or any(c.isspace() for c in url)):
            raise ValueError('Invalid Xray endpoint')
        value.port  # Check that a configured port is valid.
        path = (value.path or '/') + ('?' + value.query if value.query else '')
        return origin, path
    except BAD_SHAPE:
        raise HostError('RDS700', 'Invalid Xray HTTPS endpoint.') from None


def request(client, path, body, *, auth=False):
    try:
        return client.request('POST', path, body, json_string=auth)
    except HostError as error:
        # Do not expose host bodies, endpoint URLs or injected transport errors.
        status = error.status if type(error.status) is int and 100 <= error.status <= 599 else None
        action = 'authentication' if auth else 'GraphQL request'
        detail = f' with HTTP {status}' if status is not None else ''
        raise HostError('RDS700', f'Xray {action} failed{detail}.', status=status) from None


def page_values(page, start, limit, total=None):
    values, count, actual = array(page['results']), page['total'], page['limit']
    end = start + len(values)
    if (type(page['start']) is not int or page['start'] != start or type(count) is not int
            or type(actual) is not int or not 1 <= actual <= limit or len(values) > actual
            or (total is not None and count != total) or end > count or (end < count and not values)):
        raise ValueError('Invalid Xray pagination')
    return values, end, count


class Xray:
    def __init__(self, transport=None):
        client_id = credential('XRAY_CLIENT_ID')
        secret = credential('XRAY_CLIENT_SECRET')
        base, _ = endpoint(os.environ.get('XRAY_BASE_URL', 'https://xray.cloud.getxray.app'), origin_only=True)
        graphql, self.path = endpoint(os.environ.get('XRAY_GRAPHQL_URL', base + '/api/v2/graphql'))
        token = request(Client(base, {}, transport), '/api/v2/authenticate',
                        {'client_id': client_id, 'client_secret': secret}, auth=True)
        if any(c.isspace() for c in token):
            raise HostError('RDS700', 'Xray authentication returned an invalid bearer token.')
        self.client = Client(graphql, {'Authorization': 'Bearer ' + token}, transport)
        self._credentials = (client_id, secret, token)

    def _query(self, query, variables, field):
        payload = request(self.client, self.path, {'query': query, 'variables': variables})
        if payload.get('errors'):
            raise HostError('RDS715', 'Xray GraphQL reports errors; response data not used.')
        return payload['data'][field]

    def check(self):
        page = self._query(PROBE, {'limit': 1}, 'getTestExecutions')
        values, _, _ = page_values(page, 0, 1)
        for item in values:
            text(item['issueId'])

    def _read_run(self, run):
        key = text(run['test']['jira']['key'])
        status = text(run['status']['name'])
        final = run['status']['final']
        finished = run.get('finishedOn')
        if type(final) is not bool:
            raise ValueError('Invalid Xray final status')
        values = (key, status) if finished is None else (key, status, text(finished))
        if any(secret in value for secret in self._credentials for value in values):
            raise ValueError('Xray run contains credential data')
        return key, status, final, finished

    def _run_pages(self, issue_id, first, obj, findings):
        start, total, page, runs = 0, None, first, []
        try:
            while True:
                rows, start, total = page_values(page, start, RUN_LIMIT, total)
                for row in rows:
                    try:
                        runs.append(self._read_run(row))
                    except BAD_SHAPE:
                        findings.malformed(obj)
                if start == total:
                    return runs, total == 0
                execution = self._query(CONTINUE, {'id': issue_id, 'start': start, 'runLimit': RUN_LIMIT},
                                        'getTestExecution')
                if execution['issueId'] != issue_id:
                    raise ValueError('Unexpected execution id')
                page = execution['testRuns']
        except HostError as error:
            findings.failed(obj, error)
        except BAD_SHAPE:
            findings.malformed(obj)
        return runs, False

    def runs(self, executions, findings):
        """Yield the Jira key, readable runs and whether the execution has no runs."""
        ids = sorted(executions)
        for index in range(0, len(ids), BATCH_LIMIT):
            batch = ids[index:index + BATCH_LIMIT]
            missing = set(batch)
            start, total = 0, None
            try:
                while True:
                    page = self._query(BATCH, {'ids': batch, 'limit': len(batch), 'start': start,
                                               'runLimit': RUN_LIMIT}, 'getTestExecutions')
                    rows, start, total = page_values(page, start, len(batch), total)
                    if total > len(batch):
                        raise ValueError('Too many executions')
                    for row in rows:
                        try:
                            issue_id = text(row['issueId'])
                            if issue_id not in missing:
                                raise ValueError('Unexpected or repeated execution id')
                            missing.remove(issue_id)
                            key = executions[issue_id]
                            runs, empty = self._run_pages(issue_id, row.get('testRuns'), key + ' Xray runs', findings)
                            yield key, runs, empty
                        except BAD_SHAPE:
                            findings.malformed('Xray executions')
                    if start == total:
                        for issue_id in sorted(missing):
                            findings.malformed(executions[issue_id] + ' Xray runs')
                        break
            except HostError as error:
                findings.failed('Xray executions', error)
            except BAD_SHAPE:
                findings.malformed('Xray executions')
