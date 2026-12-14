"""Run each active FiveAxis test group in an isolated Python process and verify the result
against the frozen test ID registry (scripts/test_id_registry.json).

For every selected suite two independent fresh ``-E -B`` processes run from the repository
root with ``sys.path[0]`` = root (exactly what ``python -m unittest discover`` uses):
  1. discovery record: load only; test IDs, loader failures, first-party source roots;
  2. execution record (not with --discover-only): discover again and run; outcome per test.
The suite is COMPLETED only if: the registry lists exactly the runner's suites; discovery
equals the registry's ID multiset (no missing, extra or duplicated ID, no loader failure,
not empty); execution ran exactly the discovered IDs, each one ``success`` (a skip only if
the registry explains it); the process exited 0; every executed self-relaunch wrapper left
exactly one passing child verdict (tests/child_protocol.py); an ACTIVE suite loaded no other
versions/ source root. Loader failures are never counted as tests; wrappers and their child
tests are counted separately (unique = top-level − wrappers + child tests).

Statuses (exit code): COMPLETED (0) · FAILED (1) · BLOCKED (2, missing dependency) ·
DISCOVERED (0, --discover-only: discovery matches the registry; nothing ran, not a result) ·
SUBSET_COMPLETED (0, --select: only the selected files, checked against their part of the
registry; not a suite result). Exit code 1 if any suite FAILED, else 2 if any BLOCKED, else 0.

``--select tests/test_x.py`` (repeatable) runs only the selected test files of the suites
they belong to (targeted verification); the other suites are not run.

Environment of the suite processes: PYTHON* and the ambient FIVEAXIS_MACHINE_PROFILE are
removed (the default profile config-v1.2 applies, EXFIX-01); ``--machine-profile`` sets it
explicitly and is logged (wrapper children still follow their registry profile policy);
QT_QPA_PLATFORM=offscreen, QT_API=pyside6 and a temporary MPLCONFIGDIR as before.

Every run keeps its evidence in --out (default: a new folder in the system temp directory):
raw logs, discovery/execution records, child verdicts/records/logs and run_manifest.json
(statuses, counts, timing, profile and source identity, SHA-256 of every kept file).
"""

import argparse
import collections
import fnmatch
import hashlib
from importlib.util import find_spec, module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
ACTIVE = f'versions/v{VERSION}/source/core'
SUITES = {
    'pipeline': ('tests', 'test*.py', ('numpy', 'trimesh')),
    'machine': (f'{ACTIVE}/machine', 'test*.py', ('numpy', 'trimesh')),
    'learning': (f'{ACTIVE}/learning', 'test*.py', ('numpy', 'trimesh')),
    'render': (f'{ACTIVE}/ui', 'test_render_geometry.py', ('numpy',)),
    # GUI-PROFILE-01 / TASK-02.4: machine-profile GUI (offscreen Qt).
    'gui': (f'{ACTIVE}/ui', 'test_[hm]*.py', ('numpy', 'PySide6')),
    # TEST-HARDEN-01: stage verifier, child protocol and this runner (stdlib, fixtures only).
    'harness': ('tests/harness', 'test*.py', ()),
}
REGISTRY = ROOT / 'scripts' / 'test_id_registry.json'
HELPER = ROOT / 'tests' / 'child_protocol.py'
PROFILE_ENV = 'FIVEAXIS_MACHINE_PROFILE'
RECORD_DIR_ENV = 'FIVEAXIS_CHILD_RECORD_DIR'
DEPTH_ENV = 'FIVEAXIS_CHILD_PROTOCOL_DEPTH'
SUITE_RECORD = 'FIVEAXIS_SUITE_RECORD_V1'
RUN_MANIFEST = 'FIVEAXIS_TEST_RUN_V1'
COMPLETED, FAILED, BLOCKED, DISCOVERED = 'COMPLETED', 'FAILED', 'BLOCKED', 'DISCOVERED'
SUBSET_COMPLETED = 'SUBSET_COMPLETED'
CODES = {COMPLETED: 0, DISCOVERED: 0, SUBSET_COMPLETED: 0, FAILED: 1, BLOCKED: 2}
BOOT = ("import os, runpy, sys\n"
        "sys.path[0] = os.getcwd()   # the entry `python -m unittest` puts there\n"
        "sys.exit(runpy.run_path(sys.argv[1], run_name='fiveaxis_suite_child')"
        "['suite_child'](sys.argv[2:]))\n")


# ------------------------------------------------------------------ suite child process
def _flat(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from _flat(test)
        else:
            yield test


def _is_load_failure(test):
    return type(test).__module__ == 'unittest.loader' and type(test).__name__ == '_FailedTest'


class _SuiteRecorder(unittest.TextTestResult):
    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.entries, self._open = [], {}

    def _entry(self, test):
        entry = self._open.get(id(test))
        if entry is None:                         # class/module fixture errors
            entry = {'id': test.id(), 'outcomes': [], 'seconds': 0.0}
            self.entries.append(entry)
        return entry

    def startTest(self, test):
        super().startTest(test)
        entry = {'id': test.id(), 'outcomes': [], 'seconds': 0.0, '_t0': time.monotonic(),
                 'load_failure': _is_load_failure(test)}
        self.entries.append(entry)
        self._open[id(test)] = entry

    def stopTest(self, test):
        super().stopTest(test)
        entry = self._open.pop(id(test), None)
        if entry is not None:
            entry['seconds'] = round(time.monotonic() - entry.pop('_t0'), 6)

    def addSuccess(self, test):
        super().addSuccess(test)
        self._entry(test)['outcomes'].append('success')

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._entry(test)['outcomes'].append('failure')

    def addError(self, test, err):
        super().addError(test, err)
        self._entry(test)['outcomes'].append('error')

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._entry(test)['outcomes'].append('skip')

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._entry(test)['outcomes'].append('expected_failure')

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._entry(test)['outcomes'].append('unexpected_success')

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self._entry(test)['outcomes'].append(
                'subtest_failure' if issubclass(err[0], test.failureException)
                else 'subtest_error')


def _source_identity(root):
    real = os.path.realpath(root)
    roots = collections.Counter()
    for module in list(sys.modules.values()):
        path = getattr(module, '__file__', None)
        if not path or not os.path.isabs(path):
            continue
        p = os.path.realpath(path)
        if not (p.startswith(real + os.sep) and os.path.isfile(p)):
            continue
        rel = p[len(real) + 1:].replace(os.sep, '/')
        top = rel.split('/')[0]
        if top.startswith('.venv'):
            continue
        roots['/'.join(rel.split('/')[:3]) if top == 'versions' else
              (top if '/' in rel else '<root files>')] += 1
    core = sys.modules.get('core')
    core_file = getattr(core, '__file__', None)
    return {'first_party_roots': dict(sorted(roots.items())),
            'core_file': os.path.relpath(core_file, real) if core_file else None}


def suite_child(argv):
    """Runs inside the fresh suite process (see BOOT): discover, optionally run, record."""
    mode, directory, pattern, record_path, *select = argv
    t0 = time.monotonic()
    profile_at_start = os.environ.get(PROFILE_ENV)
    loader = unittest.TestLoader()
    if select:                                       # --select: one discovery per file
        suite = unittest.TestSuite(loader.discover(directory, name) for name in select)
    else:
        suite = loader.discover(directory, pattern)  # as `-m unittest discover -s D -p P`
    tests = list(_flat(suite))
    record = {'contract': SUITE_RECORD, 'mode': mode, 'directory': directory,
              'pattern': pattern, 'select': select,
              'ids': [t.id() for t in tests if not _is_load_failure(t)],
              'load_failures': [t.id() for t in tests if _is_load_failure(t)],
              'loader_errors': [e[-3000:] for e in loader.errors],
              'profile_env_at_start': profile_at_start,
              'python': {'executable': sys.executable, 'version': sys.version.split()[0],
                         'ignore_environment': sys.flags.ignore_environment,
                         'dont_write_bytecode': sys.flags.dont_write_bytecode}}
    ok = not record['load_failures'] and not record['loader_errors']
    if mode == 'execute':
        runner = unittest.TextTestRunner(stream=sys.stderr, verbosity=2,
                                         resultclass=_SuiteRecorder)
        result = runner.run(suite)
        record['results'] = result.entries
        record['tests_run'] = result.testsRun
        record['was_successful'] = result.wasSuccessful()
        ok = ok and result.wasSuccessful()
    record['source_identity'] = _source_identity(os.getcwd())
    record['seconds'] = round(time.monotonic() - t0, 3)
    Path(record_path).write_text(json.dumps(record, indent=1), encoding='utf-8')
    return 0 if ok else 1


# ------------------------------------------------------------------ parent
def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def load_helper():
    spec = spec_from_file_location('fiveaxis_child_protocol_runner', HELPER)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_logged(argv, env, log_path, timeout, echo):
    """Run ``argv``; stdout+stderr go to ``log_path`` (and the console if ``echo``)."""
    t0 = time.monotonic()
    with open(log_path, 'w', encoding='utf-8') as log:
        log.write(f'$ {" ".join(argv[:4])} … {" ".join(argv[5:])}\n# cwd {ROOT}\n')
        log.flush()
        proc = subprocess.Popen(argv, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors='replace')

        def pump():
            for line in proc.stdout:
                log.write(line)
                if echo:
                    sys.stdout.write(line)
                    sys.stdout.flush()
        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            code = None
        reader.join(timeout=30)
        log.write(f'\n# exit {code} after {time.monotonic() - t0:.1f} s\n')
    return code, round(time.monotonic() - t0, 3)


def read_record(path):
    try:
        record = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) and record.get('contract') == SUITE_RECORD \
        else None


def multiset_problem(actual, expected, what):
    a, e = collections.Counter(actual), collections.Counter(expected)
    if a == e:
        return None
    missing, extra = sorted((e - a).elements()), sorted((a - e).elements())
    dup = sorted(i for i, n in a.items() if n > 1)
    return (f'{what}: missing {len(missing)} {missing[:5]}, unexpected {len(extra)} '
            f'{extra[:5]}, duplicated {dup[:5]}')


def run_suite(name, directory, pattern, dependencies, reg_entry, children, base_env, out,
              args, select=None):
    print(f'\n=== {name} ===', flush=True)
    folder = out / 'suites' / name
    folder.mkdir(parents=True)
    info = {'directory': directory, 'pattern': pattern, 'select': select,
            'source_context': reg_entry.get('source_context') if reg_entry else None,
            'problems': []}

    def finish(status, *problems):
        info['problems'] += list(problems)
        info['status'] = status
        return info

    if reg_entry is None:
        return finish(FAILED, 'suite missing from the registry')
    if (reg_entry.get('directory'), reg_entry.get('pattern'),
            tuple(reg_entry.get('dependencies', ()))) != (directory, pattern, dependencies):
        return finish(FAILED, 'registry directory/pattern/dependencies differ from the runner')
    if not any((ROOT / directory).glob(pattern)):
        return finish(FAILED, f'no test files in {directory} matching {pattern}')
    missing = [module for module in dependencies if find_spec(module) is None]
    if missing:
        return finish(BLOCKED, f'missing modules: {", ".join(missing)}')
    env = dict(base_env, **{RECORD_DIR_ENV: str(folder / 'children')})
    expected = reg_entry['ids']
    if select:                       # the registry part of the selected modules only
        stems = {Path(s).stem for s in select}
        expected = [i for i in expected if i.split('.')[0] in stems]
    # 1. discovery record
    code, seconds = run_logged(
        [sys.executable, '-E', '-B', '-c', BOOT, str(Path(__file__).resolve()), 'discover',
         directory, pattern, str(folder / 'discovery.json'), *(select or [])], env,
        folder / 'discovery.log', args.suite_timeout, echo=False)
    disc = read_record(folder / 'discovery.json')
    info['discovery'] = {'exit': code, 'seconds': seconds,
                         'tests': len(disc['ids']) if disc else None,
                         'load_failures': len(disc['load_failures']) if disc else None}
    if disc is None:
        return finish(FAILED, f'discovery record missing or malformed (exit {code})')
    problems = []
    if code != 0:
        problems.append(f'discovery exited {code}')
    if disc['load_failures'] or disc['loader_errors']:
        problems.append(f'loader failures: {disc["load_failures"]}')
    if not disc['ids']:
        problems.append('empty suite: nothing discovered')
    p = multiset_problem(disc['ids'], expected, 'discovery differs from the registry')
    if p:
        problems.append(p)
    if (disc['python']['ignore_environment'], disc['python']['dont_write_bytecode']) != (1, 1):
        problems.append('suite process without -E -B')
    info['source_identity_at_load'] = disc['source_identity']
    info['profile_env_at_start'] = disc['profile_env_at_start']
    problems += context_problems(name, info['source_context'], disc['source_identity'])
    if problems:
        return finish(FAILED, *problems)
    if args.discover_only:
        info['counts'] = {'discovered': len(disc['ids'])}
        return finish(DISCOVERED)
    # 2. execution record
    code, seconds = run_logged(
        [sys.executable, '-E', '-B', '-c', BOOT, str(Path(__file__).resolve()), 'execute',
         directory, pattern, str(folder / 'execution.json'), *(select or [])], env,
        folder / 'execution.log', args.suite_timeout, echo=True)
    run = read_record(folder / 'execution.json')
    info['execution'] = {'exit': code, 'seconds': seconds}
    if code is None:
        problems.append(f'suite timed out after {args.suite_timeout} s')
    elif code != 0:
        problems.append(f'unittest exited with {code}')
    if run is None:
        return finish(FAILED, *problems, 'execution record missing or malformed')
    results = run['results']
    loads = [r['id'] for r in results if r.get('load_failure')]
    executed = [r['id'] for r in results if not r.get('load_failure')]
    if loads or run['load_failures']:
        problems.append(f'loader failures (not tests): {loads or run["load_failures"]}')
    p = multiset_problem(executed, disc['ids'], 'executed tests differ from discovery')
    if p:
        problems.append(p)
    skips = reg_entry.get('expected_skips', {})
    bad = {r['id']: r['outcomes'] for r in results if not r.get('load_failure')
           and r['outcomes'] != ['success']
           and not (r['outcomes'] == ['skip'] and r['id'] in skips)}
    if bad:
        problems.append(f'not passed: {dict(list(bad.items())[:10])} ({len(bad)} tests)')
    if run['tests_run'] != len(results):
        problems.append(f'testsRun {run["tests_run"]} != {len(results)} recorded results '
                        f'(errors outside tests)')
    if not run['was_successful']:
        problems.append('unittest result not successful')
    info['source_identity_after_run'] = run['source_identity']
    problems += context_problems(name, info['source_context'], run['source_identity'])
    # 3. wrappers and their child verdicts
    wrappers = {w: rel for rel, c in children.items() for w in c['wrapper_ids']}
    ran_wrappers = [i for i in executed if i in wrappers]
    verdicts = []
    for path in sorted((folder / 'children').glob('*.verdict.json')):
        try:
            verdicts.append(json.loads(path.read_text(encoding='utf-8')))
        except ValueError:
            problems.append(f'malformed child verdict {path.name}')
    by_wrapper = collections.defaultdict(list)
    for v in verdicts:
        by_wrapper[v.get('wrapper_id')].append(v)
    for w in ran_wrappers:
        got = by_wrapper.get(w, [])
        if len(got) != 1 or not got[0].get('ok') or not got[0].get('record_present'):
            problems.append(f'wrapper {w}: expected one passing child verdict, got '
                            f'{[(v.get("ok"), v.get("problems", [])[:1]) for v in got]}')
    stray = sorted(set(by_wrapper) - set(ran_wrappers))
    if stray:
        problems.append(f'child verdicts of unregistered or unexecuted wrappers: {stray}')
    child_tests = sum(by_wrapper[w][0].get('tests_run') or 0 for w in ran_wrappers
                      if len(by_wrapper.get(w, [])) == 1)
    skipped = sum(1 for r in results if 'skip' in r['outcomes'])
    info['counts'] = {'top_level_tests': len(executed), 'wrappers': len(ran_wrappers),
                      'plain_tests': len(executed) - len(ran_wrappers),
                      'child_tests': child_tests,
                      'unique_tests': len(executed) - len(ran_wrappers) + child_tests,
                      'skipped': skipped, 'explained_skips': sorted(skips),
                      'loader_failures': len(loads)}
    return finish(FAILED if problems else SUBSET_COMPLETED if select else COMPLETED, *problems)


def context_problems(name, context, identity):
    """An ACTIVE suite must not load another versions/ source root."""
    if context != 'ACTIVE':
        return []
    foreign = sorted(r for r in identity['first_party_roots']
                     if r.startswith('versions/') and r != f'versions/v{VERSION}/source')
    return [f'{name} is labelled ACTIVE but loaded {foreign}'] if foreign else []


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--suite', action='append', choices=SUITES,
                        help='Run only this group. Repeat to select several.')
    parser.add_argument('--discover-only', action='store_true',
                        help='Discovery records and registry comparison only (no test runs; '
                             'status DISCOVERED is not a test result).')
    parser.add_argument('--out', help='Evidence folder (new or empty). Default: a new '
                                      'folder in the system temp directory.')
    parser.add_argument('--machine-profile',
                        help=f'Explicit {PROFILE_ENV} for the suite processes (logged). '
                             'Default: the ambient variable is removed (config-v1.2).')
    parser.add_argument('--registry', default=str(REGISTRY), help=argparse.SUPPRESS)
    parser.add_argument('--suite-timeout', type=float, default=3600.0,
                        help='Seconds per suite process (default 3600).')
    parser.add_argument('--select', action='append', metavar='TEST_FILE',
                        help='Run only this repository-relative test file (repeatable); the '
                             'result is SUBSET_COMPLETED, not a suite result.')
    args = parser.parse_args(argv)
    selected = [n for n in SUITES if args.suite is None or n in args.suite]
    selections = {}
    for rel in args.select or ():
        path = (ROOT / rel).resolve()
        owners = [n for n, (d, pat, _) in SUITES.items()
                  if path.is_file() and path.parent == (ROOT / d).resolve()
                  and fnmatch.fnmatch(path.name, pat)]
        if len(owners) != 1 or owners[0] not in selected:
            print(f'--select {rel}: not a test file of exactly one selected suite '
                  f'({owners or "none"})', file=sys.stderr)
            return 1
        selections.setdefault(owners[0], []).append(path.name)
    if args.select:
        selected = [n for n in selected if n in selections]
    out = Path(args.out).resolve() if args.out else Path(tempfile.mkdtemp(
        prefix=f'fiveaxis-test-run-{time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())}-'))
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        print(f'--out must be new or empty: {out}', file=sys.stderr)
        return 1
    started = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    results, registry_problem = {}, None
    try:
        helper = load_helper()
        registry = helper.load_registry(args.registry)
        if set(registry['suites']) != set(SUITES):
            registry_problem = (f'registry suites {sorted(registry["suites"])} != runner suites '
                                f'{sorted(SUITES)}')
    except Exception as exc:          # unreadable, malformed or unreplayable registry
        registry, registry_problem = None, f'registry invalid: {exc}'
    removed = sorted(k for k in os.environ if k.startswith('PYTHON')
                     or k in (PROFILE_ENV, RECORD_DIR_ENV, DEPTH_ENV))
    profile = ({'mode': 'explicit', 'value': args.machine_profile} if args.machine_profile
               else {'mode': 'default', 'value': None,
                     'note': 'ambient variable removed; the default profile applies'})
    print(f'evidence: {out}\nmachine profile: {profile["mode"]}'
          + (f' {profile["value"]} (suite processes; wrapper children follow the registry '
             f'profile policy)' if args.machine_profile else ''), flush=True)
    with tempfile.TemporaryDirectory(prefix='fiveaxis-mpl-') as cache:
        env = {k: v for k, v in os.environ.items() if k not in removed}
        env.update(QT_QPA_PLATFORM='offscreen', QT_API='pyside6', MPLCONFIGDIR=cache)
        if args.machine_profile:
            env[PROFILE_ENV] = args.machine_profile
        for name in selected:
            if registry_problem:
                results[name] = {'status': FAILED, 'problems': [registry_problem]}
                continue
            results[name] = run_suite(name, *SUITES[name], registry['suites'].get(name),
                                      registry['children'], env, out, args,
                                      sorted(set(selections[name])) if args.select else None)
    print('\n=== Summary ===')
    totals = collections.Counter()
    for name, info in results.items():
        c = info.get('counts', {})
        for k in ('top_level_tests', 'wrappers', 'child_tests', 'unique_tests', 'skipped'):
            totals[k] += c.get(k, 0)
        detail = ''
        if info['status'] in (COMPLETED, SUBSET_COMPLETED):
            detail = (f' · {c["top_level_tests"]} top-level ({c["wrappers"]} wrappers, '
                      f'{c["plain_tests"]} plain) + {c["child_tests"]} child = '
                      f'{c["unique_tests"]} unique tests · {c["skipped"]} skips')
            if info['status'] == SUBSET_COMPLETED:
                detail += (f' · selected {len(info["select"])} file(s), not a suite '
                           f'result')
        elif info['status'] == DISCOVERED:
            detail = f' · {c["discovered"]} discovered = registry (nothing ran)'
        context = info.get('source_context')
        print(f'{name}: {info["status"]}{detail}' + (f' · {context}' if context else '')
              + ''.join(f'\n  - {p[:400]}' for p in info['problems']))
    codes = {CODES[info['status']] for info in results.values()}
    code = 1 if 1 in codes else max(codes) if codes else 1
    manifest = {
        'contract': RUN_MANIFEST, 'started_utc': started,
        'finished_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        'argv': sys.argv[1:] if argv is None else list(argv), 'root': str(ROOT),
        'version': VERSION, 'mode': 'discover-only' if args.discover_only else 'execute',
        'python': {'executable': sys.executable, 'version': sys.version.split()[0]},
        'runner_sha256': sha256(__file__), 'registry': args.registry,
        'registry_sha256': sha256(args.registry) if Path(args.registry).is_file() else None,
        'helper_sha256': sha256(HELPER) if HELPER.is_file() else None,
        'environment': {'removed': removed, 'set': ['QT_QPA_PLATFORM', 'QT_API', 'MPLCONFIGDIR',
                                                    RECORD_DIR_ENV]
                        + ([PROFILE_ENV] if args.machine_profile else [])},
        'machine_profile': profile, 'select': args.select or [],
        'suites': results, 'totals': dict(totals), 'exit': code,
        'note': 'DISCOVERED is not a test result; COMPLETED is per selected suite only; '
                'SUBSET_COMPLETED covers the --select files only'}
    manifest['files'] = {p.relative_to(out).as_posix(): sha256(p)
                         for p in sorted(out.rglob('*')) if p.is_file()}
    (out / 'run_manifest.json').write_text(json.dumps(manifest, indent=1) + '\n',
                                           encoding='utf-8')
    print(f'run manifest: {out / "run_manifest.json"} (exit {code})')
    return code


if __name__ == '__main__':
    sys.exit(main())
