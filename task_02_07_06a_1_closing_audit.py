#!/usr/bin/env python3
"""TASK-02.7.6A.1 – short closing audit WITH the complete proof sources (no recomputation).

  tests   final regression on the final sources (every group separately, exit codes,
          source-tree digest before / after) → closing_audit/tests_<UTC>/
  build   package → closing_audit/<UTC>/TASK-02_07_06A_1_closing_audit.zip:
          * docs: standalone mathematical closing report, closing audit, full report, README
          * source/: the RUNTIME CLOSURE of the proof and re-qualification code – every repo
            module actually loaded and every data file actually opened (audit hook) while the
            code builds a certified checker, runs one V2 check and one kinematic enclosure –
            at its original repo-relative path, plus the relevant unit tests
          * constants/bed_model.json: the machine constants the proof used
          * evidence/: audit and export verification, results, test exit codes
          * self-containment: the zip is extracted to a temporary directory and the proof unit
            tests are run THERE (imports resolved inside the extract, checked), then the final
            zip is re-extracted and every file re-hashed against manifest.json

Earlier results and exports are never modified (new timestamped directories only).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('task_02_07_06a_1_export',
                                               ROOT / 'scripts' / 'task_02_07_06a_1_export.py')
ex = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ex)

OUT_ROOT = ex.TASK_DIR / 'closing_audit'
FINAL_EXPORT = ex.EXPORT_ROOT / 'mtq-955a72e14e1052aa4f2c_20261125T091246Z'
DOCS = ['TASK-02_07_06A_1_MATH_PROOF.md', 'TASK-02_07_06A_1_CLOSING_AUDIT.md',
        'TASK-02_07_06A_1_REPORT.md']
TESTS_IN_PACKAGE = [
    'versions/v2.0.11/source/core/machine/test_motion_bound.py',
    'versions/v2.0.11/source/core/machine/test_motion_transition.py',
    'tests/test_requalify_study.py',
    'tests/test_requalify_export.py',
    'tests/test_closing_audit.py',
    'tests/test_logcode.py',
]
# unit tests re-run inside the extracted package: (working dir relative to the extract, args)
SELF_TESTS = [
    ('source/versions/v2.0.11/source/core/machine', ['-m', 'unittest', 'test_motion_bound']),
    ('source', ['-m', 'unittest', 'tests.test_requalify_study', 'tests.test_requalify_export',
                'tests.test_logcode']),
]

CLOSURE_SNIPPET = r'''
import importlib.util, json, sys
from pathlib import Path
root = Path(sys.argv[1]).resolve()
opened = set()
def hook(event, args):
    if event == 'open' and isinstance(args[0], str):
        opened.add(str(Path(args[0]).resolve()))
sys.addaudithook(hook)
mods = []
for name in ('task_02_07_06a_1_requalify', 'task_02_07_06a_1_export',
             'task_02_07_06a_1_closing_audit'):
    spec = importlib.util.spec_from_file_location(name, root / 'scripts' / f'{name}.py')
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    mods.append(m)
rq = mods[0]
mods += [rq.old, rq.lc]
mb, mt, hp, bs, mp = rq.mb, rq.mt, rq.hp, rq.bs, rq.mp
prof = bs._load_profile(mp.CONFIG_V1_2)
ev = hp.HeadPositionEvaluator(prof, bs.SearchSettings(z_range=(-22.999999999999996, 137.0)),
                              (210.0, 390.0))
for rule in mt.RULES:
    ck = mb.CertifiedMotionChecker(ev, mt.TransitionSettings(rule=rule))
    start, end = (270.0, 11.5, 35.0), (275.0, 11.5, 35.0)
    r = rq.certify_edge(ck, start, end, rule)
files = set()
for m in list(sys.modules.values()) + mods:
    f = getattr(m, '__file__', None)
    if f:
        p = Path(f).resolve()
        if p.is_file() and root in p.parents and '.venv' not in p.parts:
            files.add(str(p.relative_to(root)))
data = sorted(str(Path(p).relative_to(root)) for p in opened
              if root in Path(p).parents and '.venv' not in Path(p).parts
              and not p.endswith(('.py', '.pyc')) and Path(p).is_file()
              and 'headless_results' not in Path(p).parts)
print(json.dumps({'modules': sorted(files), 'data': data,
                  'check': {'status': r['status'], 'bound_lb_mm': r['bound_lb_mm']}}))
'''


def utc():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def runtime_closure(root=ROOT):
    """Repo modules loaded and data files opened by the proof / re-qualification code."""
    out = subprocess.run([sys.executable, '-c', CLOSURE_SNIPPET, str(root)], cwd=root,
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


def latest_tests():
    runs = sorted(OUT_ROOT.glob('tests_*'))
    if not runs:
        raise SystemExit('Nincs záróaudit-tesztfutás – előbb: tests')
    res = json.loads((runs[-1] / 'test_exit_codes.json').read_text())
    return runs[-1], res


def cmd_tests():
    ex.TEST_DIR = OUT_ROOT / f'tests_{utc()}'
    return ex.cmd_tests(None)


def bed_constants():
    sys.path.insert(0, str(ex.SOURCE))
    from dataclasses import asdict
    from core.machine import boundary_search as bs
    from core.machine import head_position_search as hp
    from core.machine import machine_profiles as mp
    from core.machine import motion_bound as mb
    from core.machine import motion_transition as mt
    prof = bs._load_profile(mp.CONFIG_V1_2)
    settings = bs.SearchSettings(z_range=(-22.999999999999996, 137.0))
    positions = {'C': (210.0, 210.0), 'SW': (30.0, 30.0), 'SE': (390.0, 30.0),
                 'NW': (30.0, 390.0), 'NE': (390.0, 390.0), 'N': (210.0, 390.0)}
    out = {'profile': mp.CONFIG_V1_2, 'identity': bs.identity(prof), 'positions': {}}
    for name, xy in positions.items():
        ev = hp.HeadPositionEvaluator(prof, settings, xy)
        ck = mb.CertifiedMotionChecker(ev)
        if 'bed_model' not in out:
            out['bed_model'] = json.loads(json.dumps(asdict(ck.model)))
            out['actuator_limits_mm'] = list(ck.bed.actuator_limits)
            out['max_tilt_deg'] = ck.bed.max_tilt
            out['tolerance_mm'] = ck.tol
            out['touch_mm'] = ck.touch
            out['lattice'] = json.loads(json.dumps(bs.build_lattice(ev.machine, prof, settings)
                                                   .to_json()))
        out['positions'][name] = {
            'head_xy': list(xy), 'beam_y': ev.beam_y(),
            'groups': {g: {'required_mm': v['required'],
                           'boxes': [{'corners': c.tolist(), 'axes': a.tolist()}
                                     for c, a in v['boxes']]} for g, v in ck.groups.items()}}
    out['hashes'] = {'motion_bound.module_sha256': mb.module_sha256(),
                     'motion_transition.module_sha256': mt.module_sha256(),
                     'boundary_search.engine_sha256': bs.engine_sha256(),
                     'head_position_search.module_sha256': hp.module_sha256()}
    out['settings'] = {'BOUND_VERSION': mb.BOUND_VERSION, 'EVAL_MARGIN_MM': mb.EVAL_MARGIN_MM,
                       'MOTOR_DELTA_MM': mb.MOTOR_DELTA_MM, 'TRIG_WIDEN': mb.TRIG_WIDEN,
                       'PIECES': mb.PIECES, 'SEP_PIECES': mb.SEP_PIECES,
                       'SEP_TRIGGER': mb.SEP_TRIGGER,
                       'transition': mt.TransitionSettings().to_json()}
    return out


README = """# TASK-02.7.6A.1 – closing audit package (with proof sources)

Read in this order:
1. `TASK-02_07_06A_1_MATH_PROOF.md` – standalone mathematical closing report (Hungarian):
   model, lemmas and proofs (L1–L9, T1–T3), numerical margins, validity domain, assumptions
   F1/F2, mapping of every proof step to a source function.
2. `TASK-02_07_06A_1_CLOSING_AUDIT.md` – what this audit checked and its outcome.
3. `evidence/` – audit.json (SHA mismatch rebuild, snapshot, result checks, 1.05 check),
   EXPORT_VERIFICATION.json of the main export, results_summary.json, violations.csv,
   requalified_331.csv, actuator_pockets.csv, test_exit_codes.json (final regression).
4. `constants/bed_model.json` – machine constants used by the proof (joints, rays, plate box,
   partner boxes per head position, lattice, tolerances, module hashes).
5. `source/` – the complete runtime closure of the proof and re-qualification code at the
   original repository paths (+ machine profile JSON + unit tests). It runs as is:
   `cd source/versions/v2.0.11/source/core/machine && python -m unittest test_motion_bound`.
6. `TASK-02_07_06A_1_REPORT.md` – the full engineering report (Hungarian).
7. `CLOSING_AUDIT_VERIFICATION.json` – self-containment run of the unit tests inside the
   extracted package; `manifest.json` – SHA-256 of every file.

Data too large for this package (7,021,860 edge rows: transitions_v2.fxcb, the SQLite
snapshot) are in the main export `TASK-02_07_06A_1_export_mtq-955a72e14e1052aa4f2c.tar.gz`
(SHA-256 in evidence/EXPORT_VERIFICATION.json).
Qualification of the physical machine: NOT_QUALIFIED.
"""


def run_self_tests(extract_root):
    """Run the proof unit tests inside an extracted package; imports must resolve there."""
    env = {k: v for k, v in os.environ.items() if k not in ('PYTHONPATH', 'PYTHONHOME')}
    res = []
    for rel, args in SELF_TESTS:
        cwd = Path(extract_root) / rel
        p = subprocess.run([sys.executable, *args], cwd=cwd, env=env, capture_output=True,
                           text=True)
        text = p.stdout + p.stderr
        ran = [ln for ln in text.splitlines() if ln.startswith('Ran ')]
        res.append({'cwd': rel, 'args': args, 'exit_code': p.returncode,
                    'ran': ran[-1] if ran else None,
                    'tail': text.splitlines()[-3:]})
    probe = subprocess.run(
        [sys.executable, '-c', 'import sys; sys.path.insert(0, "versions/v2.0.11/source"); '
         'from core.machine import motion_bound as mb; import core; print(mb.__file__); '
         'print(core.__file__)'], cwd=Path(extract_root) / 'source', env=env,
        capture_output=True, text=True)
    files = probe.stdout.split()
    inside = bool(files) and all(str(Path(extract_root).resolve()) in str(Path(f).resolve())
                                 for f in files)
    return {'runs': res, 'import_probe': files, 'imports_resolved_inside_package': inside,
            'passed': inside and all(r['exit_code'] == 0 for r in res)}


def render_closing_doc(template, verification, tests, tdir):
    """Fill the {{…}} fields of the closing-audit document from the verification data."""
    st = verification['self_contained_unit_tests']
    lines = []
    for r in st['runs']:
        mods = ', '.join(f'`{a}`' for a in r['args'][2:])
        tail = ' '.join(x for x in r['tail'] if x.strip())
        lines.append(f"  - {mods} (munkakönyvtár `{r['cwd']}`): kilépési kód **{r['exit_code']}** "
                     f"– {tail}")
    self_txt = ('\n' + '\n'.join(lines) +
                f"\n  - importok a kibontott csomagból: **"
                f"{'igen' if st['imports_resolved_inside_package'] else 'NEM'}**"
                "\n  - a kihagyott tesztek a csomagban nem szereplő nagy adatbázisokat "
                "(transitions.sqlite, validation.sqlite) igénylik; a repóban lefutnak (4. fejezet)")
    rows = ['| Csoport | Teszt | Kilépési kód | Napló |', '|---|---|---|---|']
    for k, v in tests['suites'].items():
        rows.append(f"| {k} | {v['ran']} | **{v['exit_code']}** | `evidence/final_{v['log']}` |")
    tests_txt = (f"Futtatás: `scripts/task_02_07_06a_1_closing_audit.py tests` – minden csoport "
                 f"külön folyamatban (`run_tests.py --suite X`), könyvtár "
                 f"`{tdir.relative_to(ROOT)}`.\n\n" + '\n'.join(rows) +
                 f"\n\nForrásfa-kivonat a futás előtt és után: "
                 f"`{tests['source_tree_after'][0][:16]}…` ({tests['source_tree_after'][1]} "
                 f"`.py` fájl) – változatlan: **{tests['source_unchanged_during_tests']}**. "
                 "Sikertelen teszt nincs; a gépi összesítés `evidence/test_exit_codes.json`.")
    mainarc = (f"`{verification['main_export_archive_sha256'][:16]}…` = rögzített "
               f"`{verification['main_export_archive_sha256_recorded'][:16]}…`")
    verdict = ('**PASS** – a forrás teljes és önállóan futtatható, a végső regresszió minden '
               'csoportja 0-s kóddal zárt, a fő export sértetlen.' if verification['passed']
               else '**FAIL** – lásd `CLOSING_AUDIT_VERIFICATION.json`.')
    return (template.replace('{{SELF}}', self_txt).replace('{{TESTS}}', tests_txt)
            .replace('{{MAINARC}}', mainarc).replace('{{VERDICT}}', verdict))


def cmd_build():
    tdir, tests = latest_tests()
    if not (tests['all_exit_zero'] and tests['source_unchanged_during_tests']):
        raise SystemExit('A záróaudit-tesztfutás nem sikeres.')
    if list(tests['source_tree_after']) != list(ex.source_tree_digest()):
        raise SystemExit('A forrás a tesztfutás óta változott – futtasd újra: tests')
    out = OUT_ROOT / utc()
    if out.exists():
        raise SystemExit(f'{out} már létezik')
    pkg = out / 'TASK-02_07_06A_1_closing_audit'
    pkg.mkdir(parents=True)
    # 1. runtime closure + tests, at their repo paths
    clo = runtime_closure()
    files = sorted(set(clo['modules']) | set(clo['data']) | set(TESTS_IN_PACKAGE))
    for rel in files:
        dst = pkg / 'source' / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dst)
    # 2. docs, constants, evidence
    for d in DOCS:
        shutil.copyfile(ROOT / d, pkg / d)
    (pkg / 'README.md').write_text(README)
    (pkg / 'constants').mkdir()
    (pkg / 'constants' / 'bed_model.json').write_text(json.dumps(bed_constants(), indent=1))
    ev = pkg / 'evidence'
    ev.mkdir()
    for src, name in ((FINAL_EXPORT / 'bundle' / 'audit.json', 'audit.json'),
                      (FINAL_EXPORT / 'EXPORT_VERIFICATION.json', 'EXPORT_VERIFICATION.json'),
                      (FINAL_EXPORT / 'bundle' / 'chatgpt' / 'results_summary.json',
                       'results_summary.json'),
                      (FINAL_EXPORT / 'bundle' / 'chatgpt' / 'violations.csv', 'violations.csv'),
                      (FINAL_EXPORT / 'bundle' / 'chatgpt' / 'requalified_331.csv',
                       'requalified_331.csv'),
                      (FINAL_EXPORT / 'bundle' / 'chatgpt' / 'actuator_pockets.csv',
                       'actuator_pockets.csv'),
                      (tdir / 'test_exit_codes.json', 'test_exit_codes.json')):
        shutil.copyfile(src, ev / name)
    for log in sorted(tdir.glob('tests_*.log')):
        shutil.copyfile(log, ev / f'final_{log.name}')
    (ev / 'source_closure.json').write_text(json.dumps(clo, indent=1))
    # 3. self-containment: run the proof unit tests inside an extracted copy
    with tempfile.TemporaryDirectory() as work:
        tmpzip = Path(work) / 'probe.zip'
        _zip(pkg, tmpzip)
        with zipfile.ZipFile(tmpzip) as z:
            z.extractall(Path(work) / 'x')
        self_test = run_self_tests(Path(work) / 'x' / pkg.name)
    main_arc = FINAL_EXPORT / 'TASK-02_07_06A_1_export_mtq-955a72e14e1052aa4f2c.tar.gz'
    verification = {
        'created_utc': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'source_closure_files': len(files), 'data_files': clo['data'],
        'closure_probe_check': clo['check'],
        'sources_equal_repository': all(ex.sha256(pkg / 'source' / f) == ex.sha256(ROOT / f)
                                         for f in files),
        'self_contained_unit_tests': self_test,
        'final_regression': {k: {'exit_code': v['exit_code'], 'ran': v['ran']}
                             for k, v in tests['suites'].items()},
        'final_regression_dir': str(tdir.relative_to(ROOT)),
        'source_tree_digest': tests['source_tree_after'],
        'main_export_archive_sha256': ex.sha256(main_arc),
        'main_export_archive_sha256_recorded': json.loads(
            (FINAL_EXPORT / 'EXPORT_VERIFICATION.json').read_text())['archive_sha256'],
    }
    verification['passed'] = bool(
        verification['sources_equal_repository'] and self_test['passed'] and
        all(v['exit_code'] == 0 for v in tests['suites'].values()) and
        verification['main_export_archive_sha256'] ==
        verification['main_export_archive_sha256_recorded'])
    (pkg / 'CLOSING_AUDIT_VERIFICATION.json').write_text(json.dumps(verification, indent=1))
    doc = render_closing_doc((ROOT / 'TASK-02_07_06A_1_CLOSING_AUDIT.md').read_text(),
                             verification, tests, tdir)
    (pkg / 'TASK-02_07_06A_1_CLOSING_AUDIT.md').write_text(doc)
    (out / 'TASK-02_07_06A_1_CLOSING_AUDIT.filled.md').write_text(doc)
    ex.write_manifest(pkg, {'purpose': 'TASK-02.7.6A.1 closing audit with proof sources',
                            'closing_audit_passed': verification['passed']})
    zpath = out / 'TASK-02_07_06A_1_closing_audit.zip'
    _zip(pkg, zpath)
    zsha = ex.sha256(zpath)
    (out / (zpath.name + '.sha256')).write_text(f'{zsha}  {zpath.name}\n')
    with tempfile.TemporaryDirectory() as work:
        with zipfile.ZipFile(zpath) as z:
            z.extractall(work)
        problems = ex.verify_manifest(Path(work) / pkg.name)
    final = {'zip': zpath.name, 'zip_sha256': zsha, 'zip_bytes': zpath.stat().st_size,
             'files': len(json.loads((pkg / 'manifest.json').read_text())['files']),
             'extracted_manifest_problems': problems,
             'closing_audit_passed': verification['passed']}
    final['passed'] = verification['passed'] and not problems
    (out / 'ZIP_VERIFICATION.json').write_text(json.dumps(final, indent=1))
    print(json.dumps({'out': str(out.relative_to(ROOT)), **final}, indent=1))
    print(json.dumps(self_test, indent=1))
    return 0 if final['passed'] else 1


def _zip(folder, path):
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for p in sorted(folder.rglob('*')):
            if p.is_file():
                z.write(p, arcname=str(Path(folder.name) / p.relative_to(folder)))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', choices=('tests', 'build'))
    a = ap.parse_args()
    sys.exit(cmd_tests() if a.command == 'tests' else cmd_build())


if __name__ == '__main__':
    main()
