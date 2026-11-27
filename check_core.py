#!/usr/bin/env python3
"""CHECK-CORE-01 – minimal, evidence-based re-verification plan (see docs/CHECK-CORE-01.md).

Commands:
  bootstrap --from-run DIR --out FILE   derive an evidence manifest from a PASS full-regression
                                        run (REGRESSION.json + VERIFY.json + BASELINE.json)
  plan --evidence FILE --out FILE [--probe NAME=CMD ...]
                                        compare the current sources with the evidence and list
                                        what must run (FULL whenever anything is unknown)
  run --plan FILE --out FILE            execute the plan exactly like scripts/run_tests.py
                                        (isolated process per test file); any failure blocks
The rules never relax an acceptance criterion: unknown, missing, inconsistent or failing
evidence ⇒ the affected check runs (or the whole regression), and a failure ⇒ BLOCKED.
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
import fnmatch
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
ACTIVE = f'versions/v{VERSION}/source'
CHECK_VERSION = 'CHECK_CORE_01_V1'
sys.path.insert(0, str(ROOT / 'scripts'))
import run_tests                                                 # noqa: E402  (suite table)

SCOPE_DIRS = (ACTIVE, 'tests', 'scripts', f'versions/v{VERSION}/config')
SCOPE_FILES = ('VERSION', 'scripts/run_tests.py', 'core/__init__.py')
# a change here can alter every suite or the test harness itself ⇒ FULL regression
INFRASTRUCTURE = ('VERSION', 'scripts/run_tests.py', 'core/__init__.py',
                  f'{ACTIVE}/core/__init__.py', f'versions/v{VERSION}/config/*')
MODULE_PACKAGES = ('core',)                                     # import roots inside ACTIVE


def utc():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, capture_output=True, text=True).stdout


def scope_files():
    out = {}
    for d in SCOPE_DIRS:
        for p in sorted((ROOT / d).rglob('*')):
            if p.is_file() and '__pycache__' not in p.parts and p.name != '.DS_Store' \
                    and not p.name.endswith('.pyc'):
                out[str(p.relative_to(ROOT))] = sha256(p)
    for f in SCOPE_FILES:
        if (ROOT / f).is_file():
            out[f] = sha256(ROOT / f)
    return out


def environment():
    from importlib.metadata import version, PackageNotFoundError
    pkgs = {}
    for name in ('numpy', 'trimesh', 'PySide6', 'matplotlib'):
        try:
            pkgs[name] = version(name)
        except PackageNotFoundError:
            pkgs[name] = None
    return {'python': platform.python_version(), 'implementation': platform.python_implementation(),
            'system': platform.system(), 'machine': platform.machine(), 'packages': pkgs,
            'executable': sys.executable}


def suite_of(path):
    """Suite whose discovery (directory, pattern) collects this test file, if any."""
    p = Path(path)
    for name, (directory, pattern, _) in run_tests.SUITES.items():
        if str(p.parent) == directory and fnmatch.fnmatch(p.name, pattern):
            return name
    return None


def is_test_file(path):
    return suite_of(path) is not None


# ---------------------------------------------------------------------------
# static import graph (module granularity, transitive)
# ---------------------------------------------------------------------------

def script_modules():
    return {p.stem for p in (ROOT / 'scripts').glob('*.py')}


def module_name(path):
    p = Path(path)
    if str(p.parent) == 'scripts' and p.suffix == '.py':
        return p.stem                                           # scripts are top-level modules
    if str(p).startswith(ACTIVE + '/') and p.suffix == '.py':
        parts = list(p.relative_to(ACTIVE).with_suffix('').parts)
        if parts[-1] == '__init__':
            parts = parts[:-1]
        return '.'.join(parts)
    return None


def imports_of(path):
    """Absolute module names imported by a file (relative imports resolved)."""
    try:
        tree = ast.parse((ROOT / path).read_text(encoding='utf-8'))
    except (SyntaxError, UnicodeDecodeError):
        return None                                             # unknown ⇒ caller goes FULL
    me = module_name(path) or ''
    package = me.rsplit('.', 1)[0] if me and not path.endswith('__init__.py') else me
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split('.')
                base = base[:len(base) - (node.level - 1)] if node.level > 1 else base
                mod = '.'.join(base + ([node.module] if node.module else []))
            else:
                mod = node.module or ''
            found.add(mod)
            found.update(f'{mod}.{a.name}' for a in node.names)
    roots = set(MODULE_PACKAGES) | script_modules()
    return {m for m in found if m.split('.')[0] in roots}


def dependents(files, changed_modules):
    """Files that (transitively) import a changed module. None if a file cannot be parsed."""
    graph = {}
    for f in files:
        if f.endswith('.py'):
            imp = imports_of(f)
            if imp is None:
                return None
            graph[f] = imp
    known = {module_name(f): f for f in files if module_name(f)}
    hit = set(changed_modules)
    changed = True
    while changed:
        changed = False
        for f, imp in graph.items():
            m = module_name(f)
            if any(i in hit or any(i.startswith(h + '.') for h in hit) for i in imp):
                key = m or f
                if key not in hit:
                    hit.add(key)
                    changed = True
    return {f for f, imp in graph.items() if (module_name(f) or f) in hit}, known


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

def cmd_bootstrap(args):
    run = (ROOT / args.from_run).resolve()
    reg = json.loads((run / 'REGRESSION.json').read_text())
    ver = json.loads((run / 'VERIFY.json').read_text())
    base = json.loads((run / 'BASELINE.json').read_text())
    porcelain = git('status', '--porcelain').splitlines()
    tracked_now = sorted(ln[3:] for ln in porcelain if not ln.startswith('??'))
    changed = ver.get('changed_and_new_files', {})
    problems = []
    if not reg.get('passed') or not reg['full'].get('all_completed'):
        problems.append('REGRESSION_NOT_PASS')
    if ver.get('result') != 'PASS':
        problems.append('VERIFY_NOT_PASS')
    if git('rev-parse', 'HEAD').strip() != base['git']['head']:
        problems.append('HEAD_MOVED')
    if any(t not in changed or sha256(ROOT / t) != changed[t] for t in tracked_now):
        problems.append('TRACKED_CHANGE_NOT_IN_EVIDENCE')
    untracked_then = set(base['git'].get('untracked', []))
    tracked_all = set(git('ls-files').splitlines())
    run_started = datetime.strptime(base['created_utc'], '%Y%m%dT%H%M%SZ').replace(
        tzinfo=timezone.utc).timestamp()
    reg_logged = (run / 'tests_full.log').stat().st_mtime
    files = {}
    for path, digest in scope_files().items():
        listed = any(path == u or path.startswith(u.rstrip('/') + '/') for u in untracked_then)
        if path in tracked_all and path not in changed:
            files[path] = digest                    # HEAD content (no tracked change)
        elif path in changed and changed[path] == digest:
            files[path] = digest                    # hash recorded by the run VERIFY
        elif listed and (ROOT / path).stat().st_mtime <= reg_logged and \
                (ROOT / path).stat().st_mtime <= max(run_started, reg_logged):
            files[path] = digest                    # untracked, unchanged since the run
    evidence = {
        'version': CHECK_VERSION, 'created_utc': utc(), 'origin_run': str(run.relative_to(ROOT)),
        'valid': not problems, 'problems': problems, 'git_head': base['git']['head'],
        'environment': environment(), 'files': files,
        'suites': {k: {'ran': v.get('ran'), 'ok': v.get('ok')}
                   for k, v in reg['full']['suites'].items()},
        'derivation': 'tracked files = HEAD + the run VERIFY changed files (hash-checked); '
                      'untracked files only if listed in the run BASELINE'}
    Path(args.out).write_text(json.dumps(evidence, indent=1, sort_keys=True))
    print('bootstrap', 'VALID' if not problems else 'INVALID ' + ','.join(problems),
          len(files), 'files')
    return 0 if not problems else 2


def cmd_plan(args):
    try:
        ev = json.loads(Path(args.evidence).read_text())
    except (OSError, ValueError):
        ev = None
    now = scope_files()
    probes = dict(p.split('=', 1) for p in (args.probe or []))
    reasons = []
    if not ev or ev.get('version') != CHECK_VERSION or not ev.get('valid'):
        reasons.append('EVIDENCE_MISSING_OR_INVALID')
    elif ev['environment'] != environment():
        reasons.append('ENVIRONMENT_CHANGED')
    elif not all(s.get('ok') for s in ev['suites'].values()) or \
            set(ev['suites']) != set(run_tests.SUITES):
        reasons.append('EVIDENCE_SUITES_INCOMPLETE')
    old = (ev or {}).get('files', {})
    changed = sorted(f for f in now if f in old and old[f] != now[f])
    added = sorted(f for f in now if f not in old)
    removed = sorted(f for f in old if f not in now)
    if removed:
        reasons.append('FILES_REMOVED')
    if any(fnmatch.fnmatch(f, pat) for f in changed + added + removed for pat in INFRASTRUCTURE):
        reasons.append('INFRASTRUCTURE_CHANGED')
    # tracked files outside the hashed scope (reference STLs, archived results that tests
    # read): git tells whether they differ from the evidence HEAD (commits + working tree)
    outside = []
    if ev and ev.get('git_head'):
        diff = subprocess.run(['git', 'diff', '--name-only', ev['git_head']], cwd=ROOT,
                              capture_output=True, text=True)
        if diff.returncode != 0:
            reasons.append('GIT_DIFF_UNKNOWN')
        else:
            outside = sorted(f for f in diff.stdout.splitlines() if f and f not in now
                             and f not in old)
    selected, why = {}, {}
    data = []
    if not reasons:
        code = [f for f in changed + added if f.endswith('.py')]
        data = [f for f in changed + added if not f.endswith('.py')] + outside
        texts = {f: (ROOT / f).read_text(encoding='utf-8', errors='replace')
                 for f in now if f.endswith('.py')}
        # conservative data rule: a file (test or module) that names the changed data file or
        # its folder depends on it; modules found this way count as changed modules
        data_names = {n for f in data for n in (Path(f).name, Path(f).parent.name) if n}
        data_users = sorted(f for f, text in texts.items()
                            if data_names and any(n in text for n in data_names))
        code_all = sorted(set(code) | {f for f in data_users if not is_test_file(f)})
        mods = {module_name(f) for f in code_all if module_name(f)}
        others = [f for f in code_all if not module_name(f)]
        dep = dependents(list(now), mods | set(others))
        if dep is None:
            reasons.append('IMPORT_GRAPH_UNKNOWN')
        else:
            hit, _ = dep
            # conservative: a test that names a changed module in its text (string imports,
            # child-interpreter runners, importlib) is selected as well
            stems = {m.rsplit('.', 1)[-1] for m in mods} | {Path(f).stem for f in others}
            for t, text in texts.items():
                if is_test_file(t) and stems and any(stem in text for stem in stems):
                    hit.add(t)
            for f in sorted(set(changed + added) | hit | set(data_users)):
                if is_test_file(f):
                    selected[f] = suite_of(f)
                    why[f] = ('CHANGED_OR_NEW_TEST' if f in changed + added
                              else 'USES_CHANGED_DATA' if f in data_users
                              else 'IMPORTS_OR_NAMES_CHANGED_MODULE')
            # a changed file inside a test directory ⇒ every test of that directory
            for f in data:
                for t in now:
                    if is_test_file(t) and (Path(t).parent == Path(f).parent
                                            or str(Path(f)).startswith('tests/')):
                        selected.setdefault(t, suite_of(t))
                        why.setdefault(t, 'DATA_CHANGED_NEAR_TEST')
            if (mods or others) and not selected:
                reasons.append('CHANGED_MODULE_WITHOUT_TEST')
    mode = 'FULL' if reasons else 'TARGETED'
    plan = {'version': CHECK_VERSION, 'created_utc': utc(), 'mode': mode,
            'full_reasons': reasons, 'evidence': args.evidence,
            'evidence_origin': (ev or {}).get('origin_run'),
            'changed': changed, 'added': added, 'removed': removed,
            'changed_outside_scope': outside, 'data_changes': data,
            'tests': [{'file': f, 'suite': s, 'reason': why[f]} for f, s in selected.items()],
            'reused_suites': ({} if mode == 'FULL' else ev['suites']),
            'probes': probes,
            'rule': 'unknown or failing ⇒ run/block; reuse only on identical file hashes, '
                    'environment and complete PASS evidence'}
    Path(args.out).write_text(json.dumps(plan, indent=1, sort_keys=True))
    print('plan', mode, reasons, len(plan['tests']), 'test files,', len(probes), 'probes')
    return 0


def _env(cache):
    return {**os.environ, 'QT_QPA_PLATFORM': 'offscreen', 'QT_API': 'pyside6',
            'MPLCONFIGDIR': cache}


def cmd_run(args):
    plan = json.loads(Path(args.plan).read_text())
    results = []
    with tempfile.TemporaryDirectory(prefix='fiveaxis-mpl-') as cache:
        env = _env(cache)
        if plan['mode'] == 'FULL':
            proc = subprocess.run([sys.executable, str(ROOT / 'scripts' / 'run_tests.py')],
                                  cwd=ROOT, env=env, capture_output=True, text=True)
            results.append({'kind': 'FULL_REGRESSION', 'exit_code': proc.returncode,
                            'tail': proc.stdout.splitlines()[-8:]})
        else:
            for t in plan['tests']:
                directory, name = str(Path(t['file']).parent), Path(t['file']).name
                proc = subprocess.run([sys.executable, '-E', '-m', 'unittest', 'discover', '-s',
                                       directory, '-p', name, '-v'], cwd=ROOT, env=env,
                                      capture_output=True, text=True)
                ran = [ln for ln in proc.stderr.splitlines() if ln.startswith('Ran ')]
                count = int(ran[-1].split()[1]) if ran else 0
                results.append({'kind': 'TEST_FILE', **t, 'exit_code': proc.returncode,
                                'tests_run': count,
                                'summary': [ln for ln in proc.stderr.splitlines()
                                            if ln.startswith('Ran ') or ln.startswith('OK')
                                            or ln.startswith('FAILED')]})
        for name, cmd in plan.get('probes', {}).items():
            proc = subprocess.run(cmd, cwd=ROOT, env=env, shell=True, capture_output=True,
                                  text=True)
            results.append({'kind': 'PROBE', 'name': name, 'command': cmd,
                            'exit_code': proc.returncode, 'tail': proc.stdout.splitlines()[-5:]})
    ok = all(r['exit_code'] == 0 and (r['kind'] != 'TEST_FILE' or r['tests_run'] > 0)
             for r in results)
    out = {'version': CHECK_VERSION, 'created_utc': utc(), 'plan': args.plan,
           'mode': plan['mode'], 'status': 'PASS' if ok else 'BLOCKED', 'results': results,
           'reused_suites': plan.get('reused_suites', {}),
           'evidence_origin': plan.get('evidence_origin')}
    Path(args.out).write_text(json.dumps(out, indent=1, sort_keys=True))
    print('run', out['status'], [(r.get('file') or r.get('name') or r['kind'], r['exit_code'])
                                 for r in results])
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('bootstrap')
    b.add_argument('--from-run', required=True)
    b.add_argument('--out', required=True)
    p = sub.add_parser('plan')
    p.add_argument('--evidence', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--probe', action='append')
    r = sub.add_parser('run')
    r.add_argument('--plan', required=True)
    r.add_argument('--out', required=True)
    args = ap.parse_args()
    return {'bootstrap': cmd_bootstrap, 'plan': cmd_plan, 'run': cmd_run}[args.cmd](args)


if __name__ == '__main__':
    sys.exit(main())
