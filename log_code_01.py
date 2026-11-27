#!/usr/bin/env python3
"""LOG-CODE-01 – convert TASK-02.7.6A results to the coded block format, verify, benchmark.

  .venv-dev/bin/python scripts/log_code_01.py convert   [--source DB] [--codec zlib]
  .venv-dev/bin/python scripts/log_code_01.py verify
  .venv-dev/bin/python scripts/log_code_01.py bench     [--repeat 3]
  .venv-dev/bin/python scripts/log_code_01.py robustness

The source SQLite is opened read-only and never modified or deleted.
Output: headless_results/log_code_01/<source run id>/
  sample_100k.sqlite / sample_100k.fxcb    first 100 000 grid transitions (+ small tables)
  transitions.fxcb                         the whole TASK-02.7.6A database
  verify.json, bench.json, robustness.json
"""
import argparse
import gc
import hashlib
import json
import os
import random
import resource
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'versions' / 'v2.0.11' / 'source'
_SAVED = list(sys.path)
sys.path.insert(0, str(SOURCE))
try:
    import core                                                     # noqa: E402
    from core.logcode import blockstore as bsf                      # noqa: E402
    from core.logcode import codebook as cbk                        # noqa: E402
finally:
    sys.path[:] = _SAVED

FP = 'c69fab729cff2435e904'
RUN = 'mtrun-df53c9ed31c06f63cb9e'
SOURCE_DB = ROOT / 'headless_results' / 'task_02_07_06a' / FP / RUN / 'transitions.sqlite'
OUT = ROOT / 'headless_results' / 'log_code_01' / RUN
SAMPLE_ROWS = 100_000
MAIN = 'grid_transitions'
QUALIFICATION = 'NOT_QUALIFIED'


# ---------------------------------------------------------------------------
# SQLite introspection / conversion
# ---------------------------------------------------------------------------

def file_sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def ro(path):
    return sqlite3.connect(f'file:{path}?mode=ro', uri=True)


def table_specs(db):
    """[(name, sql, columns, decltypes, pk, rowid)] in sqlite_master order."""
    out = []
    for name, sql in db.execute("SELECT name, sql FROM sqlite_master WHERE type='table' "
                                "AND name NOT LIKE 'sqlite_%' ORDER BY rowid"):
        info = db.execute(f'PRAGMA table_info("{name}")').fetchall()
        cols = [r[1] for r in info]
        types = [r[2] for r in info]
        pk = [r[1] for r in sorted((r for r in info if r[5]), key=lambda r: r[5])]
        rowid = 'WITHOUT ROWID' not in (sql or '').upper()
        if rowid:
            cols, types, pk = ['_rowid_'] + cols, ['INTEGER'] + types, ['_rowid_']
        out.append((name, sql, cols, types, pk, rowid))
    return out


def select_sql(name, cols, pk, rowid):
    sel = ', '.join(('rowid' if c == '_rowid_' else f'"{c}"') for c in cols)
    order = ', '.join(('rowid' if c == '_rowid_' else f'"{c}"') for c in pk)
    return f'SELECT {sel} FROM "{name}" ORDER BY {order}'


def lattice_params(db):
    row = db.execute("SELECT value FROM meta WHERE key='lattice'").fetchone()
    lat = json.loads(row[0])
    axes = dict((n, c) for _, c, n in db.execute("SELECT kind, code, name FROM codes "
                                                 "WHERE kind='axis'"))
    return {'na': lat['na'], 'nt': lat['nt'], 'nz': lat['nz'],
            'axis_azimuth': axes['azimuth'], 'axis_tilt': axes['tilt'], 'axis_z': axes['z']}


def table_profile(name, cols, lat):
    """Codes / partition / derivations of the known TASK-02.7.6A tables."""
    codes = {c: ns for c, ns in cbk.COLUMN_CODES_0276A.get(name, {}).items() if c in cols}
    partition, derive = None, {}
    if name == 'grid_transitions':
        partition = {'column': 'status', 'common': [0]}       # NO_DETECTED_VIOLATION
        derive = {'start_id': ['state_id', ['ia', 'it', 'iz'], lat],
                  'end_id': ['neighbour_id', ['axis', 'ia', 'it', 'iz'], lat]}
    elif name == 'nodes':
        derive = {'state_id': ['state_id', ['ia', 'it', 'iz'], lat]}
    return codes, partition, derive


def source_identity(db, path, sha=None):
    meta = dict(db.execute('SELECT key, value FROM meta'))
    runs = [dict(zip(('run_key', 'campaign', 'rule', 'position', 'config_id'), r))
            for r in db.execute('SELECT run_key, campaign, rule, position, config_id FROM runs')]
    return {'source_path': str(path), 'source_bytes': Path(path).stat().st_size,
            'source_sha256': sha or file_sha256(path),
            'run_id': json.loads(meta.get('run_id', 'null')),
            'schema_version': json.loads(meta.get('schema_version', 'null')),
            'fingerprint_sha256': hashlib.sha256(meta.get('fingerprint', '').encode())
            .hexdigest(),
            'qualification': json.loads(meta.get('qualification', 'null')),
            'run_config_ids': runs,
            'views': [r for r in db.execute("SELECT name, sql FROM sqlite_master "
                                            "WHERE type IN ('view','index') AND sql IS NOT NULL")]}


def convert(src, dst, codec='zlib', level=6, block_rows=16384, detail_rows=1024, limit=None,
            log=print, source_sha=None, page_rows=512):
    """SQLite → .fxcb (streaming). ``limit``: max rows of the main table (sample)."""
    db = ro(src)
    problems = cbk.DEFAULT.verify_source_codes(
        'transitions_0276a', db.execute('SELECT kind, code, name FROM codes'))
    if problems:
        raise RuntimeError('A forrás kódtáblája eltér a kódszótártól: ' + '; '.join(problems))
    lat = lattice_params(db)
    meta = {'task': 'LOG-CODE-01', 'source': source_identity(db, src, source_sha), 'limit': limit,
            'qualification': QUALIFICATION}
    t0 = time.perf_counter()
    t_read = 0.0
    counts = {}
    with bsf.BlockWriter(dst, meta, codec=codec, level=level, block_rows=block_rows,
                         detail_block_rows=detail_rows, page_rows=page_rows) as w:
        for name, sql, cols, types, pk, rowid in table_specs(db):
            codes, partition, derive = table_profile(name, cols, lat)
            w.add_table(name, cols, pk, sql=sql, decltypes=types, rowid=rowid, codes=codes,
                        partition=partition, derive=derive)
            q = select_sql(name, cols, pk, rowid)
            if limit is not None and name == MAIN:
                q += f' LIMIT {int(limit)}'
            cur = db.execute(q)
            n = 0
            while True:
                ta = time.perf_counter()
                rows = cur.fetchmany(block_rows)
                t_read += time.perf_counter() - ta
                if not rows:
                    break
                w.append(name, rows)
                n += len(rows)
            w.flush_table(name)
            counts[name] = n
    db.close()
    secs = time.perf_counter() - t0
    log(f'  konvertálva: {dst.name} {Path(dst).stat().st_size / 1e6:.1f} MB, {secs:.1f} s')
    return {'seconds': secs, 'source_read_s': t_read, 'rows': counts}


def make_sample_sqlite(src, dst, limit, limit_all=False):
    """Same schema; the first ``limit`` rows (PK order) of the main table, others whole
    (``limit_all``: every table limited – small test fixtures)."""
    if dst.exists():
        dst.unlink()
    db = ro(src)
    out = sqlite3.connect(str(dst))
    for name, sql, cols, types, pk, rowid in table_specs(db):
        out.execute(sql)
        q = select_sql(name, cols, pk, rowid)
        if name == MAIN or (limit_all and name not in ('meta', 'codes', 'runs')):
            q += f' LIMIT {int(limit)}'
        ph = ','.join('?' * len(cols))
        names = ','.join(('rowid' if c == '_rowid_' else f'"{c}"') for c in cols)
        out.executemany(f'INSERT INTO "{name}" ({names}) VALUES ({ph})', db.execute(q))
    for name, sql in db.execute("SELECT name, sql FROM sqlite_master WHERE type='view'"):
        out.execute(sql)
    out.commit()
    out.close()
    db.close()


def restore_sqlite(fxcb, dst):
    """.fxcb → a new SQLite with the original schema and rows (rowids kept)."""
    if Path(dst).exists():
        Path(dst).unlink()
    r = bsf.BlockReader(fxcb)
    out = sqlite3.connect(str(dst))
    for name, info in r.tables.items():
        out.execute(info['sql'])
        cols = info['columns']
        names = ','.join(('rowid' if c == '_rowid_' else f'"{c}"') for c in cols)
        out.executemany(f'INSERT INTO "{name}" ({names}) VALUES ({",".join("?" * len(cols))})',
                        r.rows(name))
    for _, sql in r.header['meta']['source']['views']:
        out.execute(sql)
    out.commit()
    out.close()
    r.close()


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------

def same(a, b):
    """Exact equality incl. the storage type (int vs float) and the float bits."""
    if type(a) is not type(b):
        return False
    if isinstance(a, float):
        return np.float64(a).view(np.uint64) == np.float64(b).view(np.uint64)
    return a == b


def verify(src, fxcb, limit=None):
    db = ro(src)
    r = bsf.BlockReader(fxcb)
    out = {'tables': {}, 'status': r.status, 'crc_failures': r.verify(),
           'unknown_codes': r.unknown_codes()}
    for name, sql, cols, types, pk, rowid in table_specs(db):
        q = select_sql(name, cols, pk, rowid)
        if limit is not None and name == MAIN:
            q += f' LIMIT {int(limit)}'
        n = mism = 0
        first_bad = None
        it = r.rows(name)
        for a in db.execute(q):
            b = next(it, None)
            n += 1
            if b is None or len(a) != len(b) or not all(same(x, y) for x, y in zip(a, b)):
                mism += 1
                if first_bad is None:
                    first_bad = [repr(a), repr(b)]
        extra = sum(1 for _ in it)
        out['tables'][name] = {'rows': n, 'mismatch': mism, 'extra_decoded': extra,
                               'first_mismatch': first_bad,
                               'schema_equal': r.tables[name]['sql'] == sql}
    # retained findings
    g = r.tables[MAIN]['columns']
    viol = r.select(MAIN, 'status', [1, 2, 3, 4])
    runs = {row[0]: row for row in r.rows('runs')}
    rc = r.tables['runs']['columns']
    by = {}
    for v in viol:
        run = runs[v[g.index('run_key')]]
        k = (run[rc.index('campaign')], run[rc.index('rule')],
             cbk.DEFAULT.name('t0276a.status', v[g.index('status')]))
        by['/'.join(k)] = by.get('/'.join(k), 0) + 1
    sql_by = {}
    for camp, rule, st, cnt in db.execute(
            'SELECT r.campaign, r.rule, c.name, COUNT(*) FROM grid_transitions g JOIN runs r '
            "USING (run_key) JOIN codes c ON c.kind='status' AND c.code=g.status "
            'WHERE g.status != 0 GROUP BY 1, 2, 3'):
        sql_by[f'{camp}/{rule}/{st}'] = cnt
    out['violations_fxcb'] = by
    out['violations_sqlite_full_source'] = sql_by
    cc = r.tables['case_transitions']['columns']
    cases = [row for row in r.rows('case_transitions')
             if row[cc.index('kind')] == 'sliver']
    out['sliver_cases'] = {'rows': len(cases), 'distinct': len({c[cc.index('case_id')]
                                                                for c in cases}),
                           'pose_linear_reproduced': sum(
                               1 for c in cases if c[cc.index('reproduced')] == 1)}
    out['ok'] = (all(t['mismatch'] == 0 and t['extra_decoded'] == 0 and t['schema_equal']
                     for t in out['tables'].values()) and not out['crc_failures'])
    db.close()
    r.close()
    return out


# ---------------------------------------------------------------------------
# Benchmarks (each measurement in its own process: clean peak memory)
# ---------------------------------------------------------------------------

def _rss_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024
                                                                 if sys.platform == 'darwin'
                                                                 else 1024)


def bench_task(task, fmt, path, extra):
    """Runs inside a child process; prints one JSON line."""
    base = _rss_mb()
    gc.collect()
    t0 = time.perf_counter()
    res = {}
    if fmt == 'sqlite':
        db = ro(path)
        if task == 'full_read':
            n = 0
            for name, _, cols, _, pk, rowid in table_specs(db):
                for _ in db.execute(select_sql(name, cols, pk, rowid)):
                    n += 1
            res['rows'] = n
        elif task == 'full_read_main_columns':
            rows = db.execute(f'SELECT * FROM {MAIN}').fetchall()
            res['rows'] = len(rows)
        elif task == 'partial_run':
            res['rows'] = len(db.execute(f'SELECT * FROM {MAIN} WHERE run_key=?',
                                         (extra['run_key'],)).fetchall())
        elif task == 'partial_column':
            res['rows'] = len(db.execute(f'SELECT min_slack FROM {MAIN}').fetchall())
        elif task == 'random_lookup':
            hit = 0
            t1 = time.perf_counter()
            for k in extra['keys']:
                hit += db.execute(f'SELECT * FROM {MAIN} WHERE run_key=? AND axis=? AND ia=? '
                                  'AND it=? AND iz=?', k).fetchone() is not None
            res['hits'] = hit
            res['per_lookup_us'] = (time.perf_counter() - t1) / len(extra['keys']) * 1e6
        elif task == 'violations':
            res['rows'] = len(db.execute(f'SELECT * FROM {MAIN} WHERE status != 0').fetchall())
        elif task == 'write':
            src = ro(extra['source'])
            dst = Path(extra['dst'])
            if dst.exists():
                dst.unlink()
            out = sqlite3.connect(str(dst))
            t_read = 0.0
            for name, sql, cols, _, pk, rowid in table_specs(src):
                out.execute(sql)
                q = select_sql(name, cols, pk, rowid)
                if extra.get('limit') and name == MAIN:
                    q += f' LIMIT {extra["limit"]}'
                names = ','.join(('rowid' if c == '_rowid_' else f'"{c}"') for c in cols)
                cur = src.execute(q)
                while True:
                    ta = time.perf_counter()
                    rows = cur.fetchmany(16384)
                    t_read += time.perf_counter() - ta
                    if not rows:
                        break
                    out.executemany(f'INSERT INTO "{name}" ({names}) VALUES '
                                    f'({",".join("?" * len(cols))})', rows)
            out.commit()
            out.close()
            res['source_read_s'] = t_read
            res['bytes'] = dst.stat().st_size
        db.close()
    else:
        if task == 'write':
            t_read = time.perf_counter()
            info = convert(Path(extra['source']), Path(extra['dst']), limit=extra.get('limit'),
                           codec=extra.get('codec', 'zlib'), log=lambda *_: None,
                           source_sha=extra.get('source_sha'))
            res['bytes'] = Path(extra['dst']).stat().st_size
            res['rows'] = info['rows']
            res['source_read_s'] = info['source_read_s']
        else:
            r = bsf.BlockReader(path)
            if task == 'full_read':
                n = 0
                for name in r.tables:
                    for _ in r.rows(name):
                        n += 1
                res['rows'] = n
            elif task == 'full_read_main_columns':
                cols = r.read_columns(MAIN)
                res['rows'] = len(next(iter(cols.values()))[0])
            elif task == 'partial_run':
                ents = [e for e in r.entries(MAIN) if e.first[0] <= extra['run_key'] <= e.last[0]]
                cols = r.read_columns(MAIN, entries=ents)
                rk = np.asarray(cols['run_key'][0])
                res['rows'] = int((rk == extra['run_key']).sum()) if rk.size else 0
            elif task == 'partial_column':
                res['rows'] = len(r.read_columns(MAIN, ['min_slack'])['min_slack'][0])
            elif task == 'random_lookup':
                hit = 0
                t1 = time.perf_counter()
                for k in extra['keys']:
                    hit += r.lookup(MAIN, k) is not None
                res['hits'] = hit
                res['per_lookup_us'] = (time.perf_counter() - t1) / len(extra['keys']) * 1e6
            elif task == 'violations':
                res['rows'] = len(r.select(MAIN, 'status', [1, 2, 3, 4]))
            r.close()
    res['seconds'] = time.perf_counter() - t0
    res['peak_rss_mb'] = _rss_mb()
    res['baseline_rss_mb'] = base
    print('BENCH ' + json.dumps(res))


def run_child(task, fmt, path, extra):
    arg = json.dumps({'task': task, 'fmt': fmt, 'path': str(path), 'extra': extra})
    p = subprocess.run([sys.executable, str(Path(__file__)), '_child', arg],
                       capture_output=True, text=True, check=False)
    line = next((ln for ln in p.stdout.splitlines() if ln.startswith('BENCH ')), None)
    if line is None:
        raise RuntimeError(f'{task}/{fmt}: {p.stderr[-2000:]}')
    return json.loads(line[6:])


def sample_keys(path, n_hit, n_miss, seed):
    db = ro(path)
    total = db.execute(f'SELECT COUNT(*) FROM {MAIN}').fetchone()[0]
    rng = random.Random(seed)
    want = set(rng.sample(range(total), min(n_hit, total)))
    keys = []
    for i, row in enumerate(db.execute(f'SELECT run_key, axis, ia, it, iz FROM {MAIN}')):
        if i in want:
            keys.append(list(row))
    db.close()
    rng.shuffle(keys)
    misses = [[k[0], k[1], k[2], k[3], 81 + j % 7] for j, k in enumerate(keys[:n_miss])]
    return keys + misses


def bench_dataset(label, sqlite_path, fxcb_path, source, limit, repeat, log):
    db = ro(sqlite_path)
    run_key = db.execute(f'SELECT run_key FROM {MAIN} GROUP BY run_key ORDER BY COUNT(*) DESC, '
                         'run_key LIMIT 1').fetchone()[0]          # largest run of the data
    db.close()
    keys = sample_keys(sqlite_path, 20000, 2000, 20261125)
    out = {'label': label, 'run_key_partial': run_key,
           'sqlite_bytes': Path(sqlite_path).stat().st_size,
           'fxcb_bytes': Path(fxcb_path).stat().st_size, 'tasks': {}}
    out['compression_ratio'] = out['sqlite_bytes'] / out['fxcb_bytes']
    tmp = OUT / 'bench_tmp'
    tmp.mkdir(parents=True, exist_ok=True)
    tasks = [('write', {'source': str(source), 'limit': limit,
                        'source_sha': file_sha256(source)}),
             ('full_read', {}), ('full_read_main_columns', {}),
             ('partial_run', {'run_key': run_key}), ('partial_column', {}),
             ('random_lookup', {'keys': keys}), ('violations', {})]
    for task, extra in tasks:
        for fmt, path in (('sqlite', sqlite_path), ('fxcb', fxcb_path)):
            ex = dict(extra)
            if task == 'write':
                ex['dst'] = str(tmp / f'{label}_write.{fmt}')
            runs = [run_child(task, fmt, path, ex) for _ in range(repeat)]
            best = min(runs, key=lambda x: x['seconds'])
            best['seconds_all'] = [round(x['seconds'], 4) for x in runs]
            out['tasks'].setdefault(task, {})[fmt] = best
            log(f'  [{label}] {task:24s} {fmt:6s} {best["seconds"]:8.3f} s '
                f'rss {best["peak_rss_mb"]:7.1f} MB ' +
                (f'{best["per_lookup_us"]:.1f} µs/lookup' if 'per_lookup_us' in best else ''))
    shutil.rmtree(tmp, ignore_errors=True)
    return out


# ---------------------------------------------------------------------------
# Robustness: interrupted / damaged files, unknown codes, old formats
# ---------------------------------------------------------------------------

def robustness(sample_fxcb):
    out = {}
    data = Path(sample_fxcb).read_bytes()
    full = bsf.BlockReader(sample_fxcb)
    total = full.row_count(MAIN)
    n_blocks = len(full.entries(MAIN))
    full.close()
    tmp = OUT / 'robust_tmp'
    tmp.mkdir(parents=True, exist_ok=True)
    trunc = []
    for frac in (0.95, 0.75, 0.5, 0.2):
        p = tmp / f'trunc_{frac}.fxcb'
        p.write_bytes(data[:int(len(data) * frac)])
        r = bsf.BlockReader(p)
        has = MAIN in r.tables
        rows = r.row_count(MAIN) if has else 0
        ok = all(True for name in r.tables for _ in r.rows(name))
        trunc.append({'fraction': frac, 'main_table_schema_recovered': has,
                      'tables_recovered': sorted(r.tables),
                      'committed': r.status['committed'],
                      'recovered': r.status['recovered'], 'rows_recovered': rows,
                      'rows_total': total, 'lost_tail_bytes': r.status['lost_tail_bytes'],
                      'crc_failures': len(r.verify()), 'readable': ok})
        r.close()
    out['truncation'] = trunc
    # a flipped byte inside one data block
    r = bsf.BlockReader(sample_fxcb)
    e = r.entries(MAIN)[len(r.entries(MAIN)) // 2]
    pos = r.page_span(e, 0)[0] + 5
    r.close()
    bad = bytearray(data)
    bad[pos] ^= 0xFF
    p = tmp / 'flip.fxcb'
    p.write_bytes(bytes(bad))
    r = bsf.BlockReader(p)
    out['bitflip'] = {'committed': r.status['committed'], 'crc_failures': r.verify()[:5]}
    # without the trailer (crash before commit) → scan recovery drops the damaged block
    p2 = tmp / 'flip_nocommit.fxcb'
    p2.write_bytes(bytes(bad[:-20]))
    r2 = bsf.BlockReader(p2)
    out['bitflip_uncommitted'] = {'recovered': r2.status['recovered'],
                                  'damaged_blocks': r2.status['damaged_blocks'],
                                  'rows_recovered': r2.row_count(MAIN), 'rows_total': total,
                                  'blocks_total': n_blocks}
    r.close()
    r2.close()
    # unknown / future codes survive unchanged and are reported
    p3 = tmp / 'future.fxcb'
    with bsf.BlockWriter(p3, {'test': 'future codes'}) as w:
        w.add_table('t', ['k', 'status', 'flags'], ['k'],
                    codes={'status': 't0276a.status', 'flags': 't0276a.flag'})
        w.append('t', [(1, 0, 0), (2, 7, 1 << 20 | 64), (3, 4, 16)])
    r3 = bsf.BlockReader(p3)
    rows = list(r3.rows('t'))
    out['future_codes'] = {
        'rows': rows, 'unknown_reported': r3.unknown_codes(),
        'names': [r3.codebook.name('t0276a.status', s) for _, s, _ in rows],
        'flag_names': [r3.codebook.name('t0276a.flag', f) for _, _, f in rows]}
    r3.close()
    shutil.rmtree(tmp, ignore_errors=True)
    return out


def old_formats_readable():
    """Every SQLite / CSV / JSONL result file still opens and reads (read-only)."""
    out = {'sqlite': 0, 'csv': 0, 'jsonl': 0, 'errors': []}
    base = ROOT / 'headless_results'
    for p in sorted(base.rglob('*.sqlite')):
        if 'log_code_01' in p.parts:
            continue
        try:
            db = ro(p)
            for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
                db.execute(f'SELECT * FROM "{name}" LIMIT 1').fetchall()
            db.close()
            out['sqlite'] += 1
        except Exception as exc:                                   # noqa: BLE001
            out['errors'].append(f'{p}: {exc}')
    import csv
    for p in sorted(base.rglob('*.csv')):
        try:
            with p.open(encoding='utf-8', newline='') as h:
                next(csv.reader(h), None)
            out['csv'] += 1
        except Exception as exc:                                   # noqa: BLE001
            out['errors'].append(f'{p}: {exc}')
    for p in sorted(base.rglob('*.jsonl')):
        try:
            with p.open(encoding='utf-8') as h:
                line = h.readline()
                if line.strip():
                    json.loads(line)
            out['jsonl'] += 1
        except Exception as exc:                                   # noqa: BLE001
            out['errors'].append(f'{p}: {exc}')
    return out


# ---------------------------------------------------------------------------

def main():
    if len(sys.argv) == 3 and sys.argv[1] == '_child':
        a = json.loads(sys.argv[2])
        bench_task(a['task'], a['fmt'], a['path'], a['extra'])
        return 0
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('cmd', choices=('convert', 'verify', 'bench', 'robustness', 'all'))
    ap.add_argument('--source', type=Path, default=SOURCE_DB)
    ap.add_argument('--codec', default='zlib', choices=('zlib', 'lzma'))
    ap.add_argument('--repeat', type=int, default=3)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    src = args.source
    before = file_sha256(src)
    sample_sql, sample_fx = OUT / 'sample_100k.sqlite', OUT / 'sample_100k.fxcb'
    full_fx = OUT / 'transitions.fxcb'
    cmds = ('convert', 'verify', 'robustness', 'bench') if args.cmd == 'all' else (args.cmd,)
    for cmd in cmds:
        if cmd == 'convert':
            make_sample_sqlite(src, sample_sql, SAMPLE_ROWS, limit_all=True)
            info = {'sample': convert(sample_sql, sample_fx, args.codec),
                    'full': convert(src, full_fx, args.codec)}
            (OUT / 'convert.json').write_text(json.dumps(info, indent=1), encoding='utf-8')
        elif cmd == 'verify':
            res = {'sample': verify(sample_sql, sample_fx),
                   'sample_vs_source_main_table': verify(src, sample_fx, limit=SAMPLE_ROWS)
                   ['tables'][MAIN],
                   'full': verify(src, full_fx)}
            rt = OUT / 'restored_sample.sqlite'
            restore_sqlite(sample_fx, rt)
            res['restored_sample_vs_sample'] = verify(rt, sample_fx)['ok']
            rt.unlink()
            res['old_formats'] = old_formats_readable()
            (OUT / 'verify.json').write_text(json.dumps(res, indent=1, default=str),
                                             encoding='utf-8')
            print(json.dumps({k: (v['ok'] if isinstance(v, dict) and 'ok' in v else v)
                              for k, v in res.items()}, indent=1, default=str))
        elif cmd == 'robustness':
            res = robustness(sample_fx)
            (OUT / 'robustness.json').write_text(json.dumps(res, indent=1, default=str),
                                                 encoding='utf-8')
            print(json.dumps(res, indent=1, default=str)[:3000])
        elif cmd == 'bench':
            res = {'sample_100k': bench_dataset('sample_100k', sample_sql, sample_fx, sample_sql,
                                                None, args.repeat, print),
                   'full': bench_dataset('full', src, full_fx, src, None,
                                         max(1, args.repeat - 2), print)}
            (OUT / 'bench.json').write_text(json.dumps(res, indent=1), encoding='utf-8')
    after = file_sha256(src)
    print(f'Forrás változatlan: {before == after}')
    return 0 if before == after else 1


if __name__ == '__main__':
    sys.exit(main())
