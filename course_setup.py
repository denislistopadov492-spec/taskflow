#!/usr/bin/env python3
"""Temporary, readable course bootstrap for denislistopadov492-spec/taskflow.

Run only from the manually dispatched course-setup workflow. It uses GH_TOKEN
from the environment, never writes the token to a file, and never force-pushes.
Prepared snapshots are committed with current timestamps by github-actions[bot].
"""

import argparse
import ast
import csv
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
import zipfile


REPOSITORY = 'denislistopadov492-spec/taskflow'
ORIGIN_URL = 'https://github.com/' + REPOSITORY + '.git'
BOT_NAME = 'github-actions[bot]'
BOT_EMAIL = '41898282+github-actions[bot]@users.noreply.github.com'
PHASES = ('initialize', 'api-07-09', 'resolve-conflict-and-10', 'auth-11-12', 'docs-13')
SHARED_COMMENT = '# Lab 09: shared task endpoint comment.'
LOCAL_COMMENT = '# Lab 09: validate task data locally.'
REMOTE_COMMENT = '# Lab 09: return tasks as JSON.'
RESOLVED_COMMENT = '# Lab 09: validate task data locally and return tasks as JSON.'
ENDPOINT_ANCHOR = 'def get_tasks():\n    tasks = Task.query.order_by(Task.id).all()'
ROOT_FILES = {'.gitattributes', '.gitignore', 'README.md', 'requirements.txt', 'setup.sh'}
CODE_DIRECTORIES = {'backend', 'frontend', 'docs', 'tests'}

# This credential-helper PROGRAM contains no token value. Git invokes it through
# a private process pipe. It reads GH_TOKEN only when Git requests a password.
# No credential is stored: the helper produces nothing for store/erase actions.
CREDENTIAL_HELPER = (
    '!f() { if [ "$1" = get ]; then '
    'printf "%s\\n" "username=x-access-token"; '
    'printf "password=%s\\n" "$GH_TOKEN"; fi; }; f'
)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def redact(value):
    token = os.environ.get('GH_TOKEN', '')
    return value.replace(token, '[REDACTED]') if token else value


def summary(text):
    print(redact(text), flush=True)
    destination = os.environ.get('GITHUB_STEP_SUMMARY')
    if destination:
        with Path(destination).open('a', encoding='utf-8') as stream:
            stream.write(redact(text) + '\n\n')


def command(args, cwd, check=True, show=False):
    environment = os.environ.copy()
    environment['GIT_TERMINAL_PROMPT'] = '0'
    # Do not backdate author or committer timestamps, even if a parent set them.
    environment.pop('GIT_AUTHOR_DATE', None)
    environment.pop('GIT_COMMITTER_DATE', None)
    result = subprocess.run(args, cwd=cwd, env=environment, text=True,
                            capture_output=True, timeout=180)
    if show or (check and result.returncode):
        if result.stdout:
            print(redact(result.stdout), end='', flush=True)
        if result.stderr:
            print(redact(result.stderr), end='', file=sys.stderr, flush=True)
    if check and result.returncode:
        raise RuntimeError(f'{args[0]} failed with exit code {result.returncode}')
    return result


class Git:
    def __init__(self, directory):
        self.directory = Path(directory)

    def run(self, *args, check=True, show=False):
        return command(['git', *args], self.directory, check=check, show=show)

    def text(self, *args):
        return self.run(*args).stdout.strip()

    def remote(self, *args):
        # All auth configuration is process-local (-c), not written by git config.
        options = [
            '-c', 'credential.helper=',
            '-c', 'credential.helper=' + CREDENTIAL_HELPER,
            '-c', 'http.https://github.com/.extraheader=',
        ]
        return self.run(*options, *args, show=True)

    def exists(self, reference):
        return self.run('show-ref', '--verify', '--quiet', reference, check=False).returncode == 0

    def fetch(self):
        self.remote('fetch', '--prune', 'origin')

    def checkout_remote(self, branch):
        reference = 'refs/remotes/origin/' + branch
        if not self.exists(reference):
            raise RuntimeError('Required branch does not exist: ' + branch)
        if self.exists('refs/heads/' + branch):
            self.run('switch', branch, show=True)
            self.run('merge', '--ff-only', 'origin/' + branch, show=True)
        else:
            self.run('switch', '--create', branch, '--track', 'origin/' + branch, show=True)

    def push(self, branch):
        self.remote('push', 'origin', 'HEAD:refs/heads/' + branch)

    def find_trailer(self, trailer, reference='HEAD'):
        sha = self.text('log', reference, '-1', '--format=%H', '--fixed-strings', '--grep=' + trailer)
        if sha and trailer not in self.text('show', '-s', '--format=%B', sha).splitlines():
            return ''
        return sha


def allowed_path(name):
    path = PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts or '\\' in name:
        return False
    if len(path.parts) == 1:
        return name in ROOT_FILES
    if path.parts[0] not in CODE_DIRECTORIES:
        return False
    if any(part in {'.git', '.vscode', 'venv', '.venv', '__pycache__'} for part in path.parts):
        return False
    if path.name.startswith('.env') or path.name == 'app.log':
        return False
    return path.suffix not in {'.pyc', '.pyo', '.db', '.sqlite', '.sqlite3', '.log', '.pem', '.key'}


class Bundle:
    def __init__(self, archive):
        self.archive_path = Path(archive).resolve()
        self.archive_sha256 = hashlib.sha256(self.archive_path.read_bytes()).hexdigest()
        self.stages = {}
        self.modes = {}
        with zipfile.ZipFile(self.archive_path) as bundle:
            if sum(item.file_size for item in bundle.infolist()) > 10 * 1024 * 1024:
                raise RuntimeError('Unexpectedly large course bundle')
            manifest = json.loads(bundle.read('metadata/stages.json'))
            if manifest['repository'] != REPOSITORY:
                raise RuntimeError('Bundle repository identity mismatch')
            expected_members = {'metadata/stages.json', 'metadata/backlog.csv', 'metadata/sprints.csv'}
            for stage, records in manifest['stages'].items():
                if stage not in {f'lab{number:02d}' for number in range(5, 14)}:
                    raise RuntimeError('Unexpected stage name')
                self.stages[stage] = {}
                self.modes[stage] = {}
                for record in records:
                    name = record['path']
                    if not allowed_path(name):
                        raise RuntimeError('Disallowed overlay path: ' + name)
                    member = f'stages/{stage}/{name}'
                    expected_members.add(member)
                    info = bundle.getinfo(member)
                    if (info.external_attr >> 16) & 0o170000 == 0o120000:
                        raise RuntimeError('Symlinks are not allowed in course bundle')
                    data = bundle.read(member)
                    if hashlib.sha256(data).hexdigest() != record['sha256']:
                        raise RuntimeError('Snapshot checksum mismatch: ' + member)
                    self.stages[stage][name] = data
                    self.modes[stage][name] = int(record['mode'], 8)
            if set(bundle.namelist()) != expected_members:
                raise RuntimeError('Unexpected or missing bundle members')
            if len(self.stages) != 9:
                raise RuntimeError('Expected snapshots lab05 through lab13')
            self.backlog = list(csv.DictReader(io.StringIO(bundle.read('metadata/backlog.csv').decode('utf-8-sig'))))

    def overlay(self, root, number, comment=None):
        stage = f'lab{number:02d}'
        names = []
        for name, data in self.stages[stage].items():
            if comment and name == 'backend/app.py':
                data = add_endpoint_comment(data.decode('utf-8'), comment).encode('utf-8')
            destination = Path(root) / name
            if destination.is_symlink() or any(parent.is_symlink() for parent in destination.parents):
                raise RuntimeError('Refusing to overwrite through a symlink: ' + name)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
            destination.chmod(0o755 if self.modes[stage][name] & 0o111 else 0o644)
            names.append(name)
        return sorted(names)


def add_endpoint_comment(text, comment):
    if text.count(ENDPOINT_ANCHOR) != 1:
        raise RuntimeError('Expected exactly one unchanged get_tasks endpoint anchor')
    result = text.replace(ENDPOINT_ANCHOR, 'def get_tasks():\n    ' + comment
                          + '\n    tasks = Task.query.order_by(Task.id).all()', 1)
    ast.parse(result)
    return result


def replace_exact_comment(text, old, new):
    needle = '    ' + old + '\n'
    if text.count(needle) != 1:
        raise RuntimeError('Expected exactly one known endpoint comment')
    return text.replace(needle, '    ' + new + '\n', 1)


def resolve_known_conflict(text):
    """Resolve one genuine Git conflict only when both sides are exact comments."""
    pattern = re.compile(r'^<<<<<<<[^\n]*\n(.*?)^=======\n(.*?)^>>>>>>>[^\n]*\n', re.MULTILINE | re.DOTALL)
    blocks = list(pattern.finditer(text))
    if len(blocks) != 1:
        raise RuntimeError('Expected exactly one real merge-conflict block')
    block = blocks[0]
    if block.group(1).strip() != LOCAL_COMMENT or block.group(2).strip() != REMOTE_COMMENT:
        raise RuntimeError('Conflict contains unexpected content; manual review required')
    resolved = text[:block.start()] + '    ' + RESOLVED_COMMENT + '\n' + text[block.end():]
    if re.search(r'^(<<<<<<<|=======|>>>>>>>)', resolved, re.MULTILINE):
        raise RuntimeError('Unresolved markers remain')
    ast.parse(resolved)
    return resolved


def store_text(path, text):
    Path(path).write_text(redact(text), encoding='utf-8')


def capture_git_state(git, evidence, prefix):
    for suffix, args in (
        ('status.txt', ('status', '--short')),
        ('graph.txt', ('log', '--oneline', '--graph', '--decorate', '--all', '-18')),
        ('unmerged.txt', ('ls-files', '-u')),
    ):
        result = git.run(*args, check=False)
        store_text(evidence / f'{prefix}-{suffix}', result.stdout + result.stderr)


def commit_stage(git, bundle, number, branch, records, comment=None):
    trailer = f'Course-Stage: lab{number:02d}'
    existing = git.find_trailer(trailer)
    if existing:
        records.append({'stage': number, 'result': 'already recorded', 'commit': existing})
        summary(f'Lab {number:02d}: existing stage commit `{existing}` retained.')
        return
    if comment == RESOLVED_COMMENT:
        current = (git.directory / 'backend/app.py').read_text(encoding='utf-8')
        if current.count(RESOLVED_COMMENT) != 1:
            raise RuntimeError('The resolved Lab 09 comment must exist before later stages')
    paths = bundle.overlay(git.directory, number, comment=comment)
    git.run('add', '--', *paths)
    staged = git.text('diff', '--cached', '--name-only').splitlines()
    if any(name not in paths for name in staged):
        raise RuntimeError('Unexpected staged file; refusing to include course helpers or workflow changes')
    if not staged:
        records.append({'stage': number, 'result': 'no file delta', 'commit': git.text('rev-parse', 'HEAD')})
        summary(f'Lab {number:02d}: no file delta; no empty commit created.')
        return
    message = f'Lab {number:02d}: apply prepared TaskFlow stage'
    body = trailer + '\nCourse-Bundle-SHA256: ' + bundle.archive_sha256
    git.run('commit', '-m', message, '-m', body, show=True)
    sha = git.text('rev-parse', 'HEAD')
    git.push(branch)
    records.append({'stage': number, 'result': 'committed and pushed', 'commit': sha, 'files': staged})
    summary(f'Lab {number:02d}: committed {len(staged)} changed files as `{sha}` and pushed `{branch}`.')


def require_stage(git, number, reference='HEAD'):
    if not git.find_trailer(f'Course-Stage: lab{number:02d}', reference):
        raise RuntimeError(f'Complete the earlier workflow phase for lab{number:02d} first')


def initialize(git, bundle, records):
    git.checkout_remote('main')
    commit_stage(git, bundle, 5, 'main', records)
    git.fetch()
    for branch in ('feature/api', 'feature/frontend'):
        if git.exists('refs/remotes/origin/' + branch):
            summary(f'Branch `{branch}` already exists; it was not reset.')
        else:
            git.remote('push', 'origin', 'HEAD:refs/heads/' + branch)
            summary(f'Created branch `{branch}` from current main.')


def api_07_09(git, bundle, records):
    git.checkout_remote('feature/api')
    for number in (7, 8, 9):
        commit_stage(git, bundle, number, 'feature/api', records,
                     comment=SHARED_COMMENT if number == 9 else None)
    git.fetch()
    temporary = 'lab09/local-work'
    if git.exists('refs/remotes/origin/' + temporary):
        summary('Temporary branch `lab09/local-work` already exists; it was not overwritten.')
        return
    app_path = git.directory / 'backend/app.py'
    modified = replace_exact_comment(app_path.read_text(encoding='utf-8'), SHARED_COMMENT, LOCAL_COMMENT)
    git.run('switch', '--create', temporary, show=True)
    app_path.write_text(modified, encoding='utf-8')
    git.run('add', '--', 'backend/app.py')
    git.run('commit', '-m', 'Lab 09: prepare local side of the real merge conflict', show=True)
    git.push(temporary)
    summary('Next manual UI step on `feature/api`, file `backend/app.py`: replace only '
            f'`{SHARED_COMMENT}` with `{REMOTE_COMMENT}` and commit. '
            'Then dispatch `resolve-conflict-and-10`.')


def resolve_conflict_and_10(git, bundle, records, evidence):
    existing_merge = git.find_trailer('Course-Conflict: lab09', 'origin/feature/api')
    if existing_merge:
        parents = git.text('show', '-s', '--format=%P', existing_merge).split()
        if len(parents) != 2:
            raise RuntimeError('Recorded conflict resolution is not a two-parent merge commit')
        git.checkout_remote('feature/api')
        if RESOLVED_COMMENT not in (git.directory / 'backend/app.py').read_text(encoding='utf-8'):
            raise RuntimeError('Recorded conflict resolution comment is missing')
        summary(f'Resuming after existing real merge `{existing_merge}`; no new conflict is fabricated.')
    else:
        git.checkout_remote('lab09/local-work')
        require_stage(git, 9)
        ours = git.text('show', 'HEAD:backend/app.py')
        theirs = git.text('show', 'origin/feature/api:backend/app.py')
        if LOCAL_COMMENT not in ours or REMOTE_COMMENT not in theirs:
            raise RuntimeError('Both conflict sides are not ready. Make the documented GitHub UI comment commit first.')
        ancestor = git.text('merge-base', 'HEAD', 'origin/feature/api')
        if SHARED_COMMENT not in git.text('show', ancestor + ':backend/app.py'):
            raise RuntimeError('The branches do not share the expected Lab 09 comment ancestor')
        merge = git.run('merge', '--no-ff', '--no-commit', 'origin/feature/api', check=False, show=True)
        store_text(evidence / 'merge-command.txt', merge.stdout + merge.stderr)
        capture_git_state(git, evidence, 'conflict')
        unmerged = git.text('diff', '--name-only', '--diff-filter=U').splitlines()
        if merge.returncode != 1 or unmerged != ['backend/app.py']:
            if merge.returncode == 0 and git.run('rev-parse', '--verify', 'MERGE_HEAD', check=False).returncode == 0:
                git.run('merge', '--abort')
            raise RuntimeError('Expected a real merge conflict only in backend/app.py; refusing a substitute result')
        app_path = git.directory / 'backend/app.py'
        markers = app_path.read_text(encoding='utf-8')
        store_text(evidence / 'backend-app-conflict.txt', markers)
        block = re.search(r'^<<<<<<<[^\n]*\n.*?^>>>>>>>[^\n]*$', markers, re.MULTILINE | re.DOTALL)
        if block is None:
            raise RuntimeError('Git reported a conflict, but the expected marker block is missing')
        summary('### Real Lab 09 merge conflict\n\n```text\n' + block.group(0) + '\n```')
        summary('```text\n' + (evidence / 'conflict-status.txt').read_text()
                + (evidence / 'conflict-graph.txt').read_text() + '```')
        resolved = resolve_known_conflict(markers)
        app_path.write_text(resolved, encoding='utf-8')
        store_text(evidence / 'backend-app-resolved.txt', resolved)
        git.run('add', '--', 'backend/app.py')
        if git.text('diff', '--name-only', '--diff-filter=U'):
            raise RuntimeError('Unmerged files remain')
        git.run('commit', '-m', 'Lab 09: resolve the real task endpoint comment conflict',
                '-m', 'Course-Conflict: lab09', show=True)
        existing_merge = git.text('rev-parse', 'HEAD')
        git.push('feature/api')
        capture_git_state(git, evidence, 'resolved')
        summary(f'Resolved the known comments and pushed the two-parent merge `{existing_merge}` to `feature/api` without force.')
    records.append({'stage': 9, 'result': 'real conflict resolved', 'merge_commit': existing_merge})
    commit_stage(git, bundle, 10, 'feature/api', records, comment=RESOLVED_COMMENT)
    summary('Next manual step: create and merge the Lab 10 Pull Request from `feature/api` into `main`. Keep the source branch.')


def later_stages(git, bundle, numbers, records):
    git.checkout_remote('feature/api')
    require_stage(git, 10 if numbers[0] == 11 else 12)
    if numbers[0] == 11:
        # auth follows the manually reviewed Lab 10 PR; require it in main.
        require_stage(git, 10, 'origin/main')
    git.run('merge', '--ff-only', 'origin/main', show=True)
    for number in numbers:
        commit_stage(git, bundle, number, 'feature/api', records, comment=RESOLVED_COMMENT)
    if numbers[-1] == 12:
        summary('The bundle intentionally excludes `.github/workflows/ci.yml`. Create that CI file through the GitHub UI. '
                'This script did not create or alter any workflow file.')
    if numbers[-1] == 13:
        summary('Prepared API documentation is committed. Merge the final Pull Request into main and configure Pages in the UI when ready. '
                'No Pages setting was changed by this script.')


def gh(root, *args):
    return command(['gh', *args], root).stdout.strip()


def issue_body(row, epic_url=None):
    sprint = row['sprint'] or 'несколько спринтов, см. дочерние задачи'
    epic = epic_url or 'Этот issue является эпиком.'
    body = (
        '## Описание\n\n' + row['description'] + '\n\n'
        '## План\n\n'
        '- Эпик: ' + epic + '\n'
        '- Приоритет: ' + row['priority'] + '\n'
        '- Спринт: ' + sprint + '\n'
        '- Плановый срок: ' + row['due_date'] + '\n'
        '- Начальное состояние: Backlog (работа не отмечена выполненной).\n\n'
        'Даты относятся к учебному плану, заданному ретроспективно. Они не являются датами фактического выполнения.\n\n'
        '## Definition of Done\n\n' + row['definition_of_done'] + '\n'
    )
    if re.search(r'(?<![\w/])@[A-Za-z0-9]', body):
        raise RuntimeError('User mentions are not permitted in generated issue bodies')
    return body


def create_backlog(root, bundle, evidence):
    rows = bundle.backlog
    epics = [row for row in rows if row['kind'] == 'epic']
    tasks = [row for row in rows if row['kind'] == 'lab']
    if len(epics) != 4 or len(tasks) != 34 or len({row['title'] for row in rows}) != 38:
        raise RuntimeError('Expected four distinct epics and 34 distinct lab issues')
    if {row['number'] for row in tasks} != {str(number) for number in range(1, 35)}:
        raise RuntimeError('Expected lab issue numbers 1 through 34')
    if any(row['sprint'] not in {'1', '2', '3', '4', '5', '6'} for row in tasks):
        raise RuntimeError('Unexpected sprint value')
    if any(row['status'] != 'Backlog' for row in rows):
        raise RuntimeError('CSV must not claim completed tasks')
    existing_rows = json.loads(gh(root, 'issue', 'list', '--repo', REPOSITORY, '--state', 'all',
                                 '--limit', '1000', '--json', 'number,title,url'))
    by_title = {}
    for issue in existing_rows:
        by_title.setdefault(issue['title'], []).append(issue)
    if any(len(by_title.get(row['title'], [])) > 1 for row in rows):
        raise RuntimeError('Duplicate existing issue titles require manual review')
    label_rows = json.loads(gh(root, 'label', 'list', '--repo', REPOSITORY, '--limit', '1000', '--json', 'name'))
    label_names = {row['name'] for row in label_rows}
    for label in ['epic', *[f'sprint:{number}' for number in range(1, 7)]]:
        if label not in label_names:
            gh(root, 'label', 'create', label, '--repo', REPOSITORY,
               '--color', '5319e7' if label == 'epic' else '1d76db',
               '--description', 'Course epic' if label == 'epic' else 'Planned course ' + label)
    created = []
    epic_links = {}
    for row in [*epics, *tasks]:
        label = 'epic' if row['kind'] == 'epic' else 'sprint:' + row['sprint']
        epic_url = None if row['kind'] == 'epic' else epic_links[row['epic']]
        existing = by_title.get(row['title'], [])
        if existing:
            issue = existing[0]
            # Idempotently attach the intended label; do not close, reopen,
            # assign, overwrite existing user text, or move a Project item.
            gh(root, 'issue', 'edit', str(issue['number']), '--repo', REPOSITORY, '--add-label', label)
            url = issue['url']
            result = 'existing issue retained'
        else:
            with tempfile.NamedTemporaryFile('w', suffix='.md', dir=evidence, encoding='utf-8', delete=False) as body_file:
                body_file.write(issue_body(row, epic_url))
                body_path = Path(body_file.name)
            try:
                url = gh(root, 'issue', 'create', '--repo', REPOSITORY, '--title', row['title'],
                         '--body-file', str(body_path), '--label', label)
            finally:
                body_path.unlink(missing_ok=True)
            result = 'created'
        if row['kind'] == 'epic':
            epic_links[row['epic']] = url
        created.append({'title': row['title'], 'kind': row['kind'], 'sprint': row['sprint'],
                        'url': url, 'result': result})
        summary(f'{result}: [{row["title"]}]({url})')
    store_text(evidence / 'backlog-results.json', json.dumps(created, ensure_ascii=False, indent=2))
    summary('Backlog complete: four epics and 34 lab issues are present. No Project was modified and no task was marked Done.')


def assert_identity(root):
    if os.environ.get('GITHUB_REPOSITORY') != REPOSITORY:
        raise RuntimeError('This bootstrap is restricted to ' + REPOSITORY)
    if os.environ.get('GITHUB_ACTIONS') != 'true':
        raise RuntimeError('Dispatch the prepared GitHub Actions workflow; do not run this bootstrap locally')
    if not os.environ.get('GH_TOKEN'):
        raise RuntimeError('GH_TOKEN is required from the built-in workflow token')
    git = Git(root)
    origin = git.text('remote', 'get-url', 'origin')
    if origin.rstrip('/') not in {ORIGIN_URL, ORIGIN_URL.removesuffix('.git')}:
        raise RuntimeError('Unexpected origin repository; no remote operation performed')
    if git.text('status', '--porcelain'):
        raise RuntimeError('Expected a clean checkout before starting')
    return git


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase', required=True, choices=PHASES)
    parser.add_argument('--backlog-only', action='store_true')
    args = parser.parse_args()
    if args.backlog_only and args.phase != 'initialize':
        parser.error('--backlog-only is allowed only for initialize')
    root = Path(__file__).resolve().parent
    evidence = Path(os.environ.get('RUNNER_TEMP', tempfile.gettempdir())) / 'evidence'
    evidence.mkdir(parents=True, exist_ok=True)
    git = assert_identity(root)
    bundle = Bundle(root / 'course-stages.zip')
    records = []
    started = utc_now()
    try:
        if args.backlog_only:
            create_backlog(root, bundle, evidence)
            return
        git.run('config', '--local', 'user.name', BOT_NAME)
        git.run('config', '--local', 'user.email', BOT_EMAIL)
        git.fetch()
        summary(f'## TaskFlow course phase: {args.phase}\n\nRepository: `{REPOSITORY}`. '
                f'Commits use `{BOT_NAME}` and the current runner time. Bundle SHA256: `{bundle.archive_sha256}`.')
        if args.phase == 'initialize':
            initialize(git, bundle, records)
        elif args.phase == 'api-07-09':
            api_07_09(git, bundle, records)
        elif args.phase == 'resolve-conflict-and-10':
            resolve_conflict_and_10(git, bundle, records, evidence)
        elif args.phase == 'auth-11-12':
            later_stages(git, bundle, (11, 12), records)
        else:
            later_stages(git, bundle, (13,), records)
    finally:
        capture_git_state(git, evidence, 'final')
        store_text(evidence / 'phase-results.json', json.dumps({
            'repository': REPOSITORY, 'phase': args.phase, 'backlog_only': args.backlog_only,
            'started_at_utc': started, 'finished_at_utc': utc_now(),
            'bundle_sha256': bundle.archive_sha256, 'records': records,
        }, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('ERROR: ' + redact(str(error)), file=sys.stderr)
        sys.exit(1)
