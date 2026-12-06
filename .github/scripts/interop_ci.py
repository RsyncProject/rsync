import json
from datetime import datetime, timedelta
from functools import lru_cache
import os
import re
import time
from urllib.parse import urlencode

from changes import select as select_changes
from interop_network import NetworkError, decode, download_records, fetch
from interop_policy import CI_WORKFLOW_EVENTS, CI_WORKFLOW_PATHS, ROLES

API = 'https://api.github.com/repos/RsyncProject/rsync'
WORKFLOW = 'RsyncProject/rsync/.github/workflows/interoperability-tests.yml@'
CONTROLLER_FIELDS = ('control_run_id', 'control_attempt', 'control_sha')
STARTUP_TIMEOUT = 1800
CONTROLLER_POLL_CAP = 60
CONTROLLER_LOOKBACK = 75 * 60
TIMESTAMP = r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z'
TIMESTAMP_FORMAT = '%Y-%m-%dT%H:%M:%SZ'
bound = None
api_cache = {}


class NotSelected(NetworkError):
    pass


class CIWithdrawn(NotSelected):
    pass


class PeerUnavailable(NetworkError):
    pass


def api(path, array=False):
    key = path, array
    cached = api_cache.get(key)
    request_headers = {'If-None-Match': cached[0]} if cached else {}
    for delay in (1, 2, None):
        try:
            body, headers = fetch(API + path, os.environ['GH_TOKEN'], headers=request_headers,
                                  operation='Read CI identity')
            break
        except NetworkError as error:
            if error.code == 304 and cached:
                return cached[1]
            if delay is None or not error.retryable:
                raise
            time.sleep(delay)
    if array:
        try:
            value = json.loads(body)
        except ValueError:
            raise NetworkError('Invalid JSON response') from None
        if not isinstance(value, list):
            raise NetworkError('Expected a JSON array')
    else:
        value = decode(body)
    if headers.get('ETag'):
        api_cache[key] = headers['ETag'], value
    return value


def associated_pull_request(run):
    requests = run.get('pull_requests')
    if not isinstance(requests, list) or len(requests) != 1:
        return None
    request = requests[0]
    if not isinstance(request, dict):
        return None
    number = request.get('number')
    base = request.get('base')
    head = request.get('head')
    if (type(number) is not int or number < 1
            or not isinstance(base, dict) or not isinstance(head, dict)
            or not isinstance(base.get('repo'), dict)
            or base.get('repo', {}).get('id') != 266877886
            or not re.fullmatch(r'[0-9a-f]{40}', base.get('sha', ''))
            or not re.fullmatch(r'[0-9a-f]{40}', head.get('sha', ''))):
        return None
    return request


def pull_paths(run):
    request = associated_pull_request(run)
    if request is None:
        return None
    number, base, head = request['number'], request['base'], request['head']
    current = api('/pulls/' + str(number))
    if (not isinstance(current, dict) or current.get('number') != number
            or not isinstance(current.get('base'), dict)
            or not isinstance(current.get('head'), dict)
            or not isinstance(current.get('base', {}).get('repo'), dict)
            or current.get('base', {}).get('repo', {}).get('id') != 266877886
            or current.get('base', {}).get('sha') != base['sha']
            or current.get('head', {}).get('sha') != head['sha']):
        return None
    paths = []
    statuses = {'added', 'removed', 'modified', 'renamed', 'copied', 'changed', 'unchanged'}
    for page in range(1, 31):
        files = api('/pulls/' + str(number) + '/files?per_page=100&page=' + str(page), array=True)
        if not isinstance(files, list) or len(files) > 100:
            return None
        for item in files:
            if (not isinstance(item, dict) or item.get('status') not in statuses
                    or not isinstance(item.get('filename'), str)):
                return None
            if item['status'] == 'renamed':
                if not isinstance(item.get('previous_filename'), str):
                    return None
                paths.append(item['previous_filename'])
            paths.append(item['filename'])
        if len(files) < 100:
            return paths or None
    return None


def selected(run):
    if run['event'] != 'pull_request':
        return True
    paths = pull_paths(run)
    if paths is None:
        return True
    try:
        return select_changes(paths)['interoperability'] is True
    except (TypeError, ValueError):
        return True


@lru_cache(maxsize=1)
def source():
    if os.environ.get('GITHUB_REPOSITORY_ID') != '266877886':
        raise NetworkError('Unexpected CI repository')
    event_name = os.environ['GITHUB_EVENT_NAME']
    if event_name == 'workflow_run':
        with open(os.environ['GITHUB_EVENT_PATH']) as stream:
            event = json.load(stream)
        upstream = event['workflow_run']
        if event.get('action') != 'in_progress' or upstream.get('name') != 'CI':
            raise NetworkError('Unexpected triggering workflow')
        run_id, attempt = upstream['id'], upstream['run_attempt']
    elif event_name in ('pull_request', 'push', 'schedule', 'workflow_dispatch'):
        run_id, attempt = int(os.environ['GITHUB_RUN_ID']), int(os.environ['GITHUB_RUN_ATTEMPT'])
    else:
        raise NetworkError('Unexpected CI event')
    if type(run_id) is not int or run_id < 1 or type(attempt) is not int or attempt < 1:
        raise NetworkError('Invalid CI run identity')
    run = api('/actions/runs/' + str(run_id))
    path = run.get('path')
    if (run.get('name') == 'CI' and run.get('repository', {}).get('id') == 266877886
            and path not in CI_WORKFLOW_PATHS):
        raise NotSelected('CI uses a different workflow')
    if (path not in CI_WORKFLOW_PATHS or run.get('name') != 'CI'
            or run.get('id') != run_id or run.get('repository', {}).get('id') != 266877886 or run.get('run_attempt') != attempt
            or run.get('event') not in CI_WORKFLOW_EVENTS[path]
            or not re.fullmatch(TIMESTAMP, run.get('created_at', ''))
            or not isinstance(run.get('display_title'), str) or not run['display_title']):
        raise NetworkError('CI run does not match its event')
    created = run['created_at']
    # The controller makes its own selection before it can obtain authority.
    if event_name == 'workflow_run' and not selected(run):
        raise NotSelected('CI has not selected interoperability')
    references = [item for item in run.get('referenced_workflows', []) if item.get('path', '').startswith(WORKFLOW)]
    deadline = time.monotonic() + 180
    while not references and run.get('status') in ('queued', 'in_progress') and time.monotonic() < deadline:
        time.sleep(5)
        run = api('/actions/runs/' + str(run_id))
        if run.get('run_attempt') != attempt:
            raise NetworkError('CI attempt changed during workflow selection')
        if run.get('created_at') != created:
            raise NetworkError('CI creation time changed during workflow selection')
        references = [item for item in run.get('referenced_workflows', []) if item.get('path', '').startswith(WORKFLOW)]
    if len(references) != 1 or not re.fullmatch(r'[0-9a-f]{40}', references[0].get('sha', '')):
        if not references:
            raise NotSelected('CI has not selected the interoperability workflow')
        raise NetworkError('CI has an invalid interoperability workflow selection')
    if run.get('status') == 'completed':
        raise NotSelected('CI has already completed')
    started = run.get('run_started_at')
    if not isinstance(started, str) or not re.fullmatch(TIMESTAMP, started):
        raise NetworkError('CI attempt has no valid start time')
    return dict(run_id=str(run_id), run_attempt=str(attempt), source_sha=references[0]['sha'],
                head_sha=run['head_sha'], display_title=run['display_title'],
                created_at=created, attempt_started_at=started)


def identity():
    if bound is not None:
        return dict(bound)
    state = source()
    return {key: state[key] for key in ('run_id', 'run_attempt', 'source_sha')}


def bind(record):
    global bound
    state = {key: record.get(key) for key in ('run_id', 'run_attempt', 'source_sha')}
    if (any(not isinstance(state[key], str) or not re.fullmatch(r'[1-9][0-9]*', state[key]) for key in ('run_id', 'run_attempt'))
            or not isinstance(state['source_sha'], str) or not re.fullmatch(r'[0-9a-f]{40}', state['source_sha'])):
        raise NetworkError('Invalid journal identity')
    bound = state


def artifact_name(kind, role=None):
    return 'interoperability-' + kind + ('-' + role if role else '') + '-attempt-' + identity()['run_attempt']


def validate(record, state=None):
    state = identity() if state is None else state
    if not isinstance(record, dict) or any(record.get(key) != value for key, value in state.items()):
        raise NetworkError('Record belongs to a different CI run, attempt or revision')
    return record


def check_ci_status(current, attempt):
    current_attempt = current.get('run_attempt')
    if type(current_attempt) is int:
        if current_attempt > attempt:
            raise CIWithdrawn('CI attempt was superseded')
        if current_attempt == attempt and current.get('conclusion') == 'cancelled':
            raise CIWithdrawn('CI attempt was cancelled')
    if (type(current_attempt) is not int or current_attempt != attempt
            or current.get('conclusion') in ('failure', 'cancelled', 'timed_out')
            or current.get('status') == 'completed'):
        raise NotSelected('CI has completed, was cancelled or was superseded')


def superseded_pull_request(run):
    if run.get('event') != 'pull_request':
        return False
    request = associated_pull_request(run)
    if request is None:
        return False
    head = request['head']
    repository, head_repo = run.get('head_repository'), head.get('repo')
    branch, sha = run.get('head_branch'), run.get('head_sha')
    # GitHub reports the associated PR head separately from the run's original commit.
    return (isinstance(repository, dict) and isinstance(head_repo, dict)
            and type(repository.get('id')) is int and repository['id'] > 0
            and type(head_repo.get('id')) is int and head_repo['id'] == repository['id']
            and isinstance(branch, str) and bool(branch) and head.get('ref') == branch
            and isinstance(sha, str) and re.fullmatch(r'[0-9a-f]{40}', sha) is not None
            and head['sha'] != sha)


def check_ci():
    state = identity()
    path, attempt = '/actions/runs/' + state['run_id'], state['run_attempt']
    check_ci_status(api(path), int(attempt))
    jobs_path = path + '/attempts/' + attempt + '/jobs?per_page=100'
    jobs = api(jobs_path)
    count = jobs.get('total_count')
    if type(count) is not int or not 0 <= count <= 1000:
        raise NetworkError('CI job listing exceeds limit')
    listing = list(jobs.get('jobs', []))
    for page in range(2, (count + 99) // 100 + 1):
        listing += api(jobs_path + '&page=' + str(page))['jobs']
    interop = [job for job in listing if job.get('name', '').startswith('Interoperability / ')]
    failed = [job for job in interop if job.get('conclusion') in (
        'failure', 'cancelled', 'timed_out', 'action_required')]
    failed_endpoints = [job for job in failed if job['name'] != 'Interoperability / Result']
    if failed_endpoints and all(job['conclusion'] == 'cancelled' for job in failed_endpoints):
        # Endpoint jobs can reach a terminal state before the parent run does.
        current = api(path)
        check_ci_status(current, int(attempt))
        if superseded_pull_request(current):
            raise CIWithdrawn('PR head changed; CI attempt was superseded')
    if failed:
        raise PeerUnavailable('Unavailable endpoints: '
                              + ', '.join(job['name'][len('Interoperability / '):] for job in failed))
    return [job for job in interop if job['name'] != 'Interoperability / Result']


def started_endpoints(jobs):
    state = identity()
    started, names, job_ids = {}, set(), set()
    if len(jobs) > len(ROLES):
        raise NetworkError('Unexpected endpoint job count')
    for job in jobs:
        name, job_id = job['name'], job.get('id')
        if (name in names or type(job_id) is not int or job_id < 1 or job_id in job_ids
                or job.get('run_id') != int(state['run_id'])
                or job.get('run_attempt') != int(state['run_attempt'])):
            raise NetworkError('Invalid endpoint job identity')
        names.add(name)
        job_ids.add(job_id)
        if job.get('status') not in ('in_progress', 'completed'):
            continue
        if not isinstance(job.get('started_at'), str) or not re.fullmatch(TIMESTAMP, job['started_at']):
            raise NetworkError('Invalid endpoint job start')
        started[name] = job_id, job['started_at']
    return started


def controller_binding(run):
    run_id, attempt, sha = run.get('id'), run.get('run_attempt'), run.get('head_sha')
    repository = run.get('repository')
    if (run.get('path') != '.github/workflows/interoperability.yml'
            or run.get('head_branch') != 'master' or run.get('event') != 'workflow_run'
            or not isinstance(repository, dict) or repository.get('id') != 266877886
            or type(run_id) is not int or run_id < 1 or type(attempt) is not int or attempt < 1
            or not isinstance(sha, str) or not re.fullmatch(r'[0-9a-f]{40}', sha)):
        raise NetworkError('Controller does not match the trusted workflow revision')
    return dict(control_run_id=str(run_id), control_attempt=str(attempt), control_sha=sha)


def records(kind, roles=ROLES, control=None, timeout=600):
    state = identity()
    run_id = state['run_id'] if control is None else control['control_run_id']
    expected = {artifact_name(kind, role): role for role in roles}
    checked = [None]
    started = {}
    def active():
        now = time.monotonic()
        if checked[0] is not None and now - checked[0] < 30:
            return
        checked[0] = now
        jobs = check_ci()
        if control is not None and kind != 'result':
            current = api('/actions/runs/' + run_id)
            if controller_binding(current) != control:
                raise NetworkError('Controller attempt or revision changed')
            if current.get('status') == 'completed':
                raise PeerUnavailable('Network controller has stopped')
        if kind in ('public', 'enrolment'):
            current = started_endpoints(jobs)
            if (any(name in started and started[name] != value for name, value in current.items())
                    or len(set(started) | set(current)) > len(ROLES)):
                raise NetworkError('Changed endpoint job identity during startup')
            # Runner scheduling is progress only once per endpoint. Artefact
            # churn and retries cannot renew this startup stall window.
            advanced = bool(set(current) - set(started))
            started.update(current)
            return advanced
    return {role: validate(record, state) for role, (record, _) in
            download_records(run_id, expected, timeout, progress=active).items()}


def find_controller(exclude=None):
    state = source()
    title = f"Network CI {state['run_id']} attempt {state['run_attempt']}"
    created = max(datetime.strptime(state['created_at'], TIMESTAMP_FORMAT),
                  datetime.strptime(state['attempt_started_at'], TIMESTAMP_FORMAT)
                  - timedelta(seconds=CONTROLLER_LOOKBACK)).strftime(TIMESTAMP_FORMAT)
    query = dict(branch='master', event='workflow_run', created='>=' + created, per_page=40)
    runs = []
    for page in range(1, 6):
        listing = api('/actions/workflows/interoperability.yml/runs?' + urlencode(dict(query, page=page)))
        batch = listing.get('workflow_runs')
        count = listing.get('total_count')
        if (type(count) is not int or count < 0 or not isinstance(batch, list)
                or len(batch) > 40 or count < (page - 1) * 40 + len(batch)
                or any(not isinstance(run, dict)
                       or not re.fullmatch(TIMESTAMP, run.get('created_at', '')) for run in batch)):
            raise NetworkError('Invalid controller run listing')
        runs.extend(run for run in batch if run['created_at'] >= created)
        if len(batch) < 40 or count <= page * 40 or any(run['created_at'] < created for run in batch):
            break
    else:
        raise NetworkError('Controller run listing exceeds limit')
    exact = [run for run in runs if run.get('display_title') == title and str(run.get('id')) != exclude]
    candidates = exact or [run for run in runs if run.get('display_title') == 'Network controller']
    for run in sorted(candidates, key=lambda value: value['id']):
        if str(run.get('id')) == exclude:
            continue
        control = controller_binding(run)
        names = {'interoperability-context-attempt-' + str(run['run_attempt']),
                 'interoperability-context-' + str(run['run_attempt'])}
        listing = api('/actions/runs/' + str(run['id']) + '/artifacts?per_page=100')
        if type(listing.get('total_count')) is not int or not 0 <= listing['total_count'] <= 100:
            raise NetworkError('Controller artifact listing exceeds limit')
        matches = [item for item in listing['artifacts'] if item.get('name') in names and item.get('expired') is False]
        if not matches:
            continue
        if len(matches) != 1:
            raise NetworkError('Duplicate controller context')
        name = matches[0]['name']
        metadata = download_records(str(run['id']), {name: None}, timeout=60,
                                    initial_listing=listing['artifacts'])[None][0]
        try:
            validate(metadata, {key: state[key] for key in ('run_id', 'run_attempt', 'source_sha')})
        except NetworkError:
            continue
        if any(metadata.get(key) != value for key, value in control.items()):
            raise NetworkError('Controller context has a different signing revision')
        return run
    return None


def controller():
    deadline = time.monotonic() + STARTUP_TIMEOUT
    delay = 5
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        run = find_controller()
        if run is not None:
            if run.get('conclusion') in ('failure', 'cancelled', 'timed_out'):
                raise PeerUnavailable('Network controller failed')
            return controller_binding(run)
        time.sleep(min(delay, remaining))
        delay = min(delay * 2, CONTROLLER_POLL_CAP)
    raise NetworkError('Trusted controller did not start')


def published(kind, timeout=600, *, control=None):
    return records(kind, (None,), controller() if control is None else control, timeout)[None]


def write(root, kind, **data):
    path = root / (kind + '.json')
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(dict(identity(), **data), sort_keys=True) + '\n')
    temporary.replace(path)
