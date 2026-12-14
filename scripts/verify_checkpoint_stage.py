#!/usr/bin/env python3
"""Fail-closed verifier of a staged checkpoint index (VERIFY-FIX-01).

Read-only: it never stages, commits, writes the index or the object store. It answers one
question after an approved ``git add``: does the index hold exactly the approved change set,
byte for byte and mode for mode, on the approved HEAD, with the worktree equal to the index?

Usage (from anywhere; --repo defaults to the repository that contains this script):

  python3 scripts/verify_checkpoint_stage.py \\
      --manifest <repo-relative manifest> --seal <repo-relative seal> \\
      --seal-sha256 <approved digest> [--repo DIR] [--git GIT] [--json-out FILE]

Approval chain (no circular self-hashing, no trust in an unpinned self-generated digest):
  1. The checkpoint task writes the manifest (schema below). It lists every candidate path
     and every checkpoint-owned output (allowlist) with SHA-256 and Git mode, but neither its
     own bytes nor the seal: a file cannot contain its own digest.
  2. The seal (schema below) binds the manifest digest, the manifest path and HEAD.
  3. The seal's SHA-256 is pinned OUTSIDE both files, in the approved checkpoint plan, and is
     obtained BEFORE staging. It is given here as --seal-sha256; without it nothing passes.
  4. The manifest and the seal are themselves part of the expected index change set: their
     staged bytes must equal the verified bytes (manifest via the seal, seal via the pin).

Manifest (JSON object, exactly these keys; JSON with duplicate keys/NaN is rejected):
  {"schema": "FIVEAXIS_CHECKPOINT_STAGE_MANIFEST_V1",
   "checkpoint": "<name>",
   "head": "<40 lower-case hex: the commit the index must sit on>",
   "manifest_path": "<repo-relative path of this manifest>",
   "seal_path": "<repo-relative path of the seal>",
   "entries":     [ENTRY, ...],   # ordinary candidate paths
   "own_outputs": [ENTRY, ...]}   # explicit allowlist of checkpoint-owned outputs
                                  # (stage path list, report, …: all hashed)
  ENTRY = {"path": "<repo-relative>", "operation": "add" | "modify",
           "sha256": "<64 lower-case hex of the exact bytes>", "mode": "100644" | "100755",
           optional "baseline_blob": "<40 hex Git blob id at HEAD; only with modify>"}
Seal (JSON object, exactly these keys):
  {"schema": "FIVEAXIS_CHECKPOINT_STAGE_SEAL_V1", "checkpoint": "<name>", "head": "<40 hex>",
   "manifest_path": "<repo-relative>", "manifest_sha256": "<64 hex>"}

Not modelled in V1, therefore rejected: deletions, renames (seen as deletion + addition),
symlinks (120000), submodules (160000), type changes, unmerged entries, intent-to-add
entries, skip-worktree/assume-unchanged flags, content filters/normalisation
(filter, text, eol, crlf, ident, working-tree-encoding attributes; core.autocrlf), disabled
core.fileMode, and GIT_DIR/GIT_INDEX_FILE/GIT_WORK_TREE-style environment redirection.

Schema V2 (CHECKPOINT-04): the same manifest/seal keys and the same approval chain, with
"schema": "FIVEAXIS_CHECKPOINT_STAGE_MANIFEST_V2" / "FIVEAXIS_CHECKPOINT_STAGE_SEAL_V2"
(a V2 manifest needs a V2 seal and vice versa; V1 files are verified exactly as before).
Every V2 entry has exactly the keys of its operation, nothing optional:
  add    {"path", "operation": "add", "sha256", "mode"}
  modify {"path", "operation": "modify", "sha256", "mode", "baseline_blob", "baseline_mode"}
  delete {"path", "operation": "delete", "baseline_blob", "baseline_mode", "baseline_sha256"}
  move   {"path" (new), "operation": "move", "from_path" (old), "sha256", "mode",
          "baseline_blob", "baseline_mode", "baseline_sha256"}
baseline_* describe the HEAD entry (Git blob id, mode, SHA-256 of its bytes); sha256/mode
describe the staged bytes. A move is byte- and mode-identical (sha256 == baseline_sha256,
mode == baseline_mode); a changed move must be approved as delete + add. own_outputs only
take add/modify. The index must hold exactly: every add/modify/move target with the approved
bytes and mode, every delete and move source absent (also from the worktree), the manifest
and the seal, and nothing else. Every path and from_path is unique (case-insensitive).
Symlinks, submodules, type changes, conflicts, flags and filters stay rejected as in V1.

Git is only read through NUL-delimited plumbing (ls-files -z --stage, ls-tree -r -z,
diff-index -z --ita-invisible-in-index, ls-files -z -v, check-attr -z, cat-file blob);
every exit status is checked; an empty blob is valid content, never a failed read.

Exit codes: 0 PASS · 1 MISMATCH (index/worktree/HEAD differ from the approved set)
            2 INVALID_INPUT (arguments, manifest, seal, approval pin, environment)
            3 GIT_ERROR (any git invocation failed). No retries.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import unicodedata

MANIFEST_SCHEMA = 'FIVEAXIS_CHECKPOINT_STAGE_MANIFEST_V1'
SEAL_SCHEMA = 'FIVEAXIS_CHECKPOINT_STAGE_SEAL_V1'
VERDICT_SCHEMA = 'FIVEAXIS_CHECKPOINT_STAGE_VERDICT_V1'
PASS, MISMATCH, INVALID_INPUT, GIT_ERROR = 0, 1, 2, 3
VERDICTS = {PASS: 'PASS', MISMATCH: 'MISMATCH', INVALID_INPUT: 'INVALID_INPUT',
            GIT_ERROR: 'GIT_ERROR'}
OPERATIONS = ('add', 'modify')
MODES = ('100644', '100755')
MANIFEST_KEYS = {'schema', 'checkpoint', 'head', 'manifest_path', 'seal_path', 'entries',
                 'own_outputs'}
SEAL_KEYS = {'schema', 'checkpoint', 'head', 'manifest_path', 'manifest_sha256'}
ENTRY_KEYS = {'path', 'operation', 'sha256', 'mode'}
ENTRY_OPTIONAL = {'baseline_blob'}
MANIFEST_SCHEMA_V2 = 'FIVEAXIS_CHECKPOINT_STAGE_MANIFEST_V2'
SEAL_SCHEMA_V2 = 'FIVEAXIS_CHECKPOINT_STAGE_SEAL_V2'
ENTRY_V2_KEYS = {
    'add': {'path', 'operation', 'sha256', 'mode'},
    'modify': {'path', 'operation', 'sha256', 'mode', 'baseline_blob', 'baseline_mode'},
    'delete': {'path', 'operation', 'baseline_blob', 'baseline_mode', 'baseline_sha256'},
    'move': {'path', 'operation', 'from_path', 'sha256', 'mode', 'baseline_blob',
             'baseline_mode', 'baseline_sha256'},
}
OWN_OPERATIONS_V2 = ('add', 'modify')
SHA256 = re.compile(r'[0-9a-f]{64}\Z')
OID = re.compile(r'[0-9a-f]{40}\Z')
REDIRECT_ENV = ('GIT_DIR', 'GIT_INDEX_FILE', 'GIT_WORK_TREE', 'GIT_OBJECT_DIRECTORY',
                'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_COMMON_DIR',
                'GIT_REPLACE_REF_BASE', 'GIT_NO_REPLACE_OBJECTS', 'GIT_GRAFT_FILE')
CONTENT_ATTRIBUTES = ('filter', 'text', 'eol', 'crlf', 'ident', 'working-tree-encoding')
SPECIAL_MODES = {'120000': 'symlink', '160000': 'submodule (gitlink)', '040000': 'tree'}


class Failure(Exception):
    """Stops verification with an exit code (INVALID_INPUT or GIT_ERROR)."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class Git:
    """Runs git -C <repo> with a checked exit status; every argv is logged."""

    def __init__(self, repo, executable='git'):
        self.repo, self.executable, self.log = str(repo), executable, []

    def __call__(self, *args, stdin=None, ok_codes=(0,)):
        argv = [self.executable, '-C', self.repo, *args]
        env = {**os.environ, 'GIT_OPTIONAL_LOCKS': '0', 'LC_ALL': 'C'}
        try:
            p = subprocess.run(argv, input=stdin, capture_output=True, env=env, check=False,
                               timeout=300)
        except (OSError, subprocess.SubprocessError) as exc:
            self.log.append({'argv': argv[3:], 'exit': None, 'error': repr(exc)})
            raise Failure(GIT_ERROR, f'git {" ".join(args[:2])} could not run: {exc!r}')
        self.log.append({'argv': argv[3:], 'exit': p.returncode,
                         'stderr': p.stderr.decode('utf-8', 'replace')[-500:]})
        if p.returncode not in ok_codes:
            raise Failure(GIT_ERROR, f'git {" ".join(args[:2])} exited {p.returncode}: '
                                     f'{p.stderr.decode("utf-8", "replace").strip()[:300]}')
        return p.returncode, p.stdout


def strict_json(data, what):
    def pairs(items):
        keys = [k for k, _ in items]
        if len(keys) != len(set(keys)):
            raise Failure(INVALID_INPUT, f'{what}: duplicate JSON key')
        return dict(items)

    def constant(name):
        raise Failure(INVALID_INPUT, f'{what}: non-finite JSON number {name}')
    try:
        text = data.decode('utf-8')
        return json.loads(text, object_pairs_hook=pairs, parse_constant=constant)
    except (UnicodeDecodeError, ValueError) as exc:
        raise Failure(INVALID_INPUT, f'{what}: not valid UTF-8 JSON ({exc})')


def check_path(path, what):
    """Repo-relative, normalised, POSIX, NFC; no traversal, no absolute path, no .git."""
    if not isinstance(path, str) or not path:
        raise Failure(INVALID_INPUT, f'{what}: path must be a non-empty string')
    bad = None
    parts = path.split('/')
    if '\0' in path:
        bad = 'NUL byte'
    elif path.startswith('/') or re.match(r'[A-Za-z]:', path):
        bad = 'absolute path'
    elif '\\' in path:
        bad = 'backslash'
    elif any(p in ('', '.', '..') for p in parts):
        bad = 'empty, "." or ".." segment (traversal/non-normalised)'
    elif any(p.casefold() == '.git' for p in parts):
        bad = '.git segment'
    elif unicodedata.normalize('NFC', path) != path:
        bad = 'not NFC-normalised'
    elif PurePosixPath(path).as_posix() != path:
        bad = 'not normalised'
    if bad:
        raise Failure(INVALID_INPUT, f'{what}: {bad}: {path!r}')
    return path


def check_entry(entry, what):
    if not isinstance(entry, dict):
        raise Failure(INVALID_INPUT, f'{what}: entry must be an object')
    keys = set(entry)
    if not ENTRY_KEYS <= keys or keys - ENTRY_KEYS - ENTRY_OPTIONAL:
        raise Failure(INVALID_INPUT, f'{what}: keys {sorted(keys)}; required '
                                     f'{sorted(ENTRY_KEYS)}, optional {sorted(ENTRY_OPTIONAL)}')
    path = check_path(entry['path'], what)
    if entry['operation'] not in OPERATIONS:
        raise Failure(INVALID_INPUT, f'{what}: unknown operation {entry["operation"]!r} for '
                                     f'{path!r} (supported: {", ".join(OPERATIONS)})')
    if not isinstance(entry['sha256'], str) or not SHA256.match(entry['sha256']):
        raise Failure(INVALID_INPUT, f'{what}: malformed sha256 for {path!r}')
    if entry['mode'] not in MODES:
        raise Failure(INVALID_INPUT, f'{what}: unsupported mode {entry["mode"]!r} for '
                                     f'{path!r} (supported: {", ".join(MODES)})')
    if 'baseline_blob' in entry:
        if entry['operation'] != 'modify':
            raise Failure(INVALID_INPUT, f'{what}: baseline_blob only with modify: {path!r}')
        if not isinstance(entry['baseline_blob'], str) or not OID.match(entry['baseline_blob']):
            raise Failure(INVALID_INPUT, f'{what}: malformed baseline_blob for {path!r}')
    return entry


def check_entry_v2(entry, what, operations):
    """V2 entry: exactly the keys of its operation; a move must be byte/mode-identical."""
    if not isinstance(entry, dict):
        raise Failure(INVALID_INPUT, f'{what}: entry must be an object')
    op = entry.get('operation')
    if op not in operations:
        raise Failure(INVALID_INPUT, f'{what}: unknown operation {op!r} for '
                                     f'{entry.get("path")!r} (supported: {", ".join(operations)})')
    keys, required = set(entry), ENTRY_V2_KEYS[op]
    if keys != required:
        raise Failure(INVALID_INPUT, f'{what}: keys {sorted(keys)} for {op}; exactly '
                                     f'{sorted(required)} required')
    path = check_path(entry['path'], what)
    if op == 'move':
        check_path(entry['from_path'], f'{what} (from_path)')
    for key in ('sha256', 'baseline_sha256'):
        if key in required and (not isinstance(entry[key], str) or not SHA256.match(entry[key])):
            raise Failure(INVALID_INPUT, f'{what}: malformed {key} for {path!r}')
    for key in ('mode', 'baseline_mode'):
        if key in required and entry[key] not in MODES:
            raise Failure(INVALID_INPUT, f'{what}: unsupported {key} {entry[key]!r} for '
                                         f'{path!r} (supported: {", ".join(MODES)})')
    if 'baseline_blob' in required and (not isinstance(entry['baseline_blob'], str)
                                        or not OID.match(entry['baseline_blob'])):
        raise Failure(INVALID_INPUT, f'{what}: malformed baseline_blob for {path!r}')
    if op == 'move' and (entry['sha256'] != entry['baseline_sha256']
                         or entry['mode'] != entry['baseline_mode']):
        raise Failure(INVALID_INPUT, f'{what}: move {entry["from_path"]!r} -> {path!r} is not '
                                     f'byte- and mode-identical (approve delete + add instead)')
    return entry


def load_manifest(data, manifest_arg, seal_arg):
    m = strict_json(data, 'manifest')
    if not isinstance(m, dict) or set(m) != MANIFEST_KEYS:
        raise Failure(INVALID_INPUT, f'manifest: keys must be exactly {sorted(MANIFEST_KEYS)}')
    if m['schema'] == MANIFEST_SCHEMA_V2:
        return load_manifest_v2(m, manifest_arg, seal_arg)
    if m['schema'] != MANIFEST_SCHEMA:
        raise Failure(INVALID_INPUT, f'manifest: schema {m["schema"]!r} != {MANIFEST_SCHEMA}'
                                     f' (or {MANIFEST_SCHEMA_V2})')
    if not isinstance(m['checkpoint'], str) or not m['checkpoint']:
        raise Failure(INVALID_INPUT, 'manifest: checkpoint must be a non-empty string')
    if not isinstance(m['head'], str) or not OID.match(m['head']):
        raise Failure(INVALID_INPUT, 'manifest: head must be 40 lower-case hex digits')
    if m['manifest_path'] != manifest_arg or m['seal_path'] != seal_arg:
        raise Failure(INVALID_INPUT, 'manifest: manifest_path/seal_path differ from the '
                                     'verified --manifest/--seal paths')
    for key in ('entries', 'own_outputs'):
        if not isinstance(m[key], list):
            raise Failure(INVALID_INPUT, f'manifest: {key} must be a list')
    entries = [check_entry(e, 'manifest.entries') for e in m['entries']]
    own = [check_entry(e, 'manifest.own_outputs') for e in m['own_outputs']]
    seen = {}
    for e in entries + own + [{'path': manifest_arg}, {'path': seal_arg}]:
        key = unicodedata.normalize('NFC', e['path']).casefold()
        if key in seen:
            raise Failure(INVALID_INPUT, f'manifest: duplicate path {e["path"]!r}'
                          + ('' if seen[key] == e['path'] else
                             f' (case-insensitive clash with {seen[key]!r})'))
        seen[key] = e['path']
    if not entries:
        raise Failure(INVALID_INPUT, 'manifest: no candidate entries')
    return m, entries, own


def load_manifest_v2(m, manifest_arg, seal_arg):
    """V2 body checks (keys and schema already checked by load_manifest)."""
    if not isinstance(m['checkpoint'], str) or not m['checkpoint']:
        raise Failure(INVALID_INPUT, 'manifest: checkpoint must be a non-empty string')
    if not isinstance(m['head'], str) or not OID.match(m['head']):
        raise Failure(INVALID_INPUT, 'manifest: head must be 40 lower-case hex digits')
    if m['manifest_path'] != manifest_arg or m['seal_path'] != seal_arg:
        raise Failure(INVALID_INPUT, 'manifest: manifest_path/seal_path differ from the '
                                     'verified --manifest/--seal paths')
    for key in ('entries', 'own_outputs'):
        if not isinstance(m[key], list):
            raise Failure(INVALID_INPUT, f'manifest: {key} must be a list')
    entries = [check_entry_v2(e, 'manifest.entries', tuple(ENTRY_V2_KEYS))
               for e in m['entries']]
    own = [check_entry_v2(e, 'manifest.own_outputs', OWN_OPERATIONS_V2)
           for e in m['own_outputs']]
    seen = {}
    paths = [e['path'] for e in entries + own] + [e['from_path'] for e in entries
                                                  if e['operation'] == 'move']
    for path in paths + [manifest_arg, seal_arg]:
        key = unicodedata.normalize('NFC', path).casefold()
        if key in seen:
            raise Failure(INVALID_INPUT, f'manifest: duplicate path {path!r}'
                          + ('' if seen[key] == path else
                             f' (case-insensitive clash with {seen[key]!r})'))
        seen[key] = path
    if not entries:
        raise Failure(INVALID_INPUT, 'manifest: no candidate entries')
    return m, entries, own


def load_seal(data, manifest_arg, manifest_bytes, manifest):
    s = strict_json(data, 'seal')
    if not isinstance(s, dict) or set(s) != SEAL_KEYS:
        raise Failure(INVALID_INPUT, f'seal: keys must be exactly {sorted(SEAL_KEYS)}')
    expected_schema = SEAL_SCHEMA_V2 if manifest['schema'] == MANIFEST_SCHEMA_V2 else SEAL_SCHEMA
    if s['schema'] != expected_schema:
        raise Failure(INVALID_INPUT, f'seal: schema {s["schema"]!r} != {expected_schema}')
    if s['manifest_path'] != manifest_arg:
        raise Failure(INVALID_INPUT, 'seal: manifest_path differs from --manifest')
    if s['manifest_sha256'] != hashlib.sha256(manifest_bytes).hexdigest():
        raise Failure(INVALID_INPUT, 'seal: manifest_sha256 does not match the manifest bytes '
                                     '(manifest changed after sealing)')
    if s['head'] != manifest['head'] or s['checkpoint'] != manifest['checkpoint']:
        raise Failure(INVALID_INPUT, 'seal: head/checkpoint differ from the manifest')
    return s


def parse_ls_files_stage(raw):
    out = {}
    for rec in raw.split(b'\0'):
        if not rec:
            continue
        meta, _, path = rec.partition(b'\t')
        mode, oid, stage = meta.decode('ascii').split(' ')
        out.setdefault(path.decode('utf-8', 'surrogateescape'), []).append((mode, oid, stage))
    return out


def parse_ls_tree(raw):
    out = {}
    for rec in raw.split(b'\0'):
        if not rec:
            continue
        meta, _, path = rec.partition(b'\t')
        mode, kind, oid = meta.decode('ascii').split(' ')
        out[path.decode('utf-8', 'surrogateescape')] = (mode, kind, oid)
    return out


def parse_diff_index(raw):
    fields = raw.split(b'\0')
    out, i = {}, 0
    while i < len(fields) and fields[i]:
        meta = fields[i].decode('ascii')
        src_mode, dst_mode, src_oid, dst_oid, status = meta[1:].split(' ')
        path = fields[i + 1].decode('utf-8', 'surrogateescape')
        out[path] = (status, src_mode, dst_mode, src_oid, dst_oid)
        i += 2
    return out


def parse_check_attr(raw):
    fields = raw.split(b'\0')
    out = {}
    for i in range(0, len(fields) - 2, 3):
        path = fields[i].decode('utf-8', 'surrogateescape')
        out.setdefault(path, {})[fields[i + 1].decode()] = fields[i + 2].decode()
    return out


def verify(args, git):
    """Returns (code, problems, facts). Raises Failure for INVALID_INPUT / GIT_ERROR."""
    redirected = sorted(k for k in REDIRECT_ENV if k in os.environ)
    if redirected:
        raise Failure(INVALID_INPUT, f'git environment redirection is not supported: '
                                     f'{", ".join(redirected)}')
    if not args.seal_sha256 or not SHA256.match(args.seal_sha256):
        raise Failure(INVALID_INPUT, '--seal-sha256 must be the externally approved 64-hex '
                                     'digest of the seal (obtained before staging)')
    manifest_arg = check_path(args.manifest, '--manifest')
    seal_arg = check_path(args.seal, '--seal')
    if manifest_arg == seal_arg:
        raise Failure(INVALID_INPUT, '--manifest and --seal must be different files')
    repo = Path(args.repo).resolve()
    _, top = git('rev-parse', '--show-toplevel')
    if Path(top.decode('utf-8').rstrip('\n')).resolve() != repo:
        raise Failure(INVALID_INPUT, f'--repo {repo} is not the top level of its repository')
    raw = {}
    for name, rel in (('manifest', manifest_arg), ('seal', seal_arg)):
        p = repo / rel
        try:
            st = os.lstat(p)
        except OSError as exc:
            raise Failure(INVALID_INPUT, f'{name} unreadable in the worktree: {exc}')
        if not stat.S_ISREG(st.st_mode):
            raise Failure(INVALID_INPUT, f'{name} is not a regular file: {rel!r}')
        raw[name] = p.read_bytes()
    seal_digest = hashlib.sha256(raw['seal']).hexdigest()
    if seal_digest != args.seal_sha256:
        raise Failure(INVALID_INPUT, 'seal digest differs from the approved --seal-sha256 '
                                     '(seal changed or not the approved one)')
    manifest, entries, own = load_manifest(raw['manifest'], manifest_arg, seal_arg)
    load_seal(raw['seal'], manifest_arg, raw['manifest'], manifest)

    problems = []
    _, head = git('rev-parse', '--verify', '--end-of-options', 'HEAD^{commit}')
    head = head.decode('ascii').strip()
    if head != manifest['head']:
        problems.append(f'HEAD is {head}, the manifest was approved on {manifest["head"]}')
    _, cfg = git('config', '-z', '--list')
    config = {}
    for item in cfg.split(b'\0'):
        if item:
            key, _, value = item.decode('utf-8', 'replace').partition('\n')
            config[key.lower()] = value
    if config.get('core.autocrlf', 'false').lower() not in ('false', ''):
        problems.append(f'core.autocrlf={config["core.autocrlf"]} normalises content '
                        f'(unsupported)')
    if config.get('core.filemode', 'true').lower() == 'false':
        problems.append('core.fileMode=false: executable bits are not tracked (unsupported)')

    index = parse_ls_files_stage(git('ls-files', '-z', '--stage')[1])
    tree = parse_ls_tree(git('ls-tree', '-r', '-z', '--full-tree', head)[1])
    unmerged = sorted(p for p, v in index.items() if any(s != '0' for _, _, s in v))
    problems += [f'unmerged (conflict) entry: {p!r}' for p in unmerged]
    computed = {}
    for path in sorted(set(index) | set(tree)):
        if path in unmerged:
            continue
        i = index.get(path, [None])[0]
        t = tree.get(path)
        if i is None:
            computed[path] = ('D', t[0], '000000', t[2], None)
        elif t is None:
            computed[path] = ('A', '000000', i[0], None, i[1])
        elif (t[0], t[2]) != (i[0], i[1]):
            computed[path] = ('M' if t[0] == i[0] or {t[0], i[0]} <= set(MODES) else 'T',
                              t[0], i[0], t[2], i[1])
    visible = parse_diff_index(git('diff-index', '--cached', '-z', '--no-renames',
                                   '--ita-invisible-in-index', '--ignore-submodules=none',
                                   '--raw', head)[1])
    for path in sorted(set(computed) - set(visible)):
        problems.append(f'index entry is not part of the next commit (intent-to-add?): '
                        f'{path!r}')
    for path in sorted(set(visible) - set(computed) - set(unmerged)):
        problems.append(f'git diff-index reports a change the index listing does not: '
                        f'{path!r}')
    flags_raw = git('ls-files', '-z', '-v')[1]
    flags = {}
    for rec in flags_raw.split(b'\0'):
        if rec:
            flags[rec[2:].decode('utf-8', 'surrogateescape')] = rec[:1].decode()

    v2 = manifest['schema'] == MANIFEST_SCHEMA_V2
    if v2:
        expected = {}
        for e in entries:
            if e['operation'] == 'delete':
                expected[e['path']] = dict(e, role='deletion')
            elif e['operation'] == 'move':
                expected[e['path']] = dict(e, role='move target')
                expected[e['from_path']] = dict(e, path=e['from_path'], role='move source')
            else:
                expected[e['path']] = dict(e, role='entry')
    else:
        expected = {e['path']: dict(e, role='entry') for e in entries}
    expected.update({e['path']: dict(e, role='own_output') for e in own})
    expected[manifest_arg] = {'path': manifest_arg, 'role': 'manifest', 'mode': '100644',
                              'sha256': hashlib.sha256(raw['manifest']).hexdigest(),
                              'operation': None}
    expected[seal_arg] = {'path': seal_arg, 'role': 'seal', 'mode': '100644',
                          'sha256': args.seal_sha256, 'operation': None}
    changed = set(computed)
    for path in sorted(changed - set(expected)):
        kind = {'D': 'deletion', 'A': 'addition', 'M': 'modification',
                'T': 'type change'}[computed[path][0]]
        problems.append(f'unexpected staged change ({kind}): {path!r}')
    for path in sorted(set(expected) - changed - set(unmerged)):
        problems.append(f'expected {expected[path]["role"]} is not staged: {path!r}')
    if v2:
        for path in sorted(expected):
            if expected[path]['role'] in ('deletion', 'move source') and path not in tree:
                problems.append(f'approved {expected[path]["role"]} is not at HEAD: {path!r}')

    attrs = {}
    targets = sorted(set(expected) & changed)
    if targets:
        attrs = parse_check_attr(git('check-attr', '-z', '--stdin', '--all',
                                     stdin=b'\0'.join(p.encode('utf-8') for p in targets)
                                     + b'\0')[1])
    for path in targets:
        e, (status, src_mode, dst_mode, src_oid, dst_oid) = expected[path], computed[path]
        if v2 and e['role'] in ('deletion', 'move source'):
            problems += removal_problems(git, repo, path, e, computed[path])
            continue
        if status == 'D':
            if v2:
                problems.append(f'approved as {e["operation"] or e["role"]} but staged as a '
                                f'deletion: {path!r}')
            else:
                problems.append(f'deletion is not supported in V1: {path!r}')
            continue
        if dst_mode in SPECIAL_MODES or (src_mode in SPECIAL_MODES):
            problems.append(f'{SPECIAL_MODES.get(dst_mode, SPECIAL_MODES.get(src_mode))} '
                            f'entry is not supported: {path!r}')
            continue
        if status == 'T':
            problems.append(f'type change is not supported: {path!r}')
            continue
        if dst_mode != e['mode']:
            problems.append(f'staged mode {dst_mode} != approved {e["mode"]}: {path!r}')
        if e['operation'] == 'add' and status != 'A':
            problems.append(f'approved as add but exists at HEAD: {path!r}')
        if e['operation'] == 'modify' and status != 'M':
            problems.append(f'approved as modify but absent at HEAD: {path!r}')
        if e['operation'] == 'move':
            if status != 'A':
                problems.append(f'approved as move target but exists at HEAD: {path!r}')
            if dst_oid != e['baseline_blob']:
                problems.append(f'staged blob {dst_oid} != move source blob '
                                f'{e["baseline_blob"]}: {path!r}')
        elif e.get('baseline_blob') and src_oid != e['baseline_blob']:
            problems.append(f'HEAD blob {src_oid} != approved baseline_blob: {path!r}')
        if v2 and e['operation'] == 'modify' and src_mode != e['baseline_mode']:
            problems.append(f'HEAD mode {src_mode} != approved baseline_mode: {path!r}')
        flag = flags.get(path, '?')
        if flag != 'H':
            problems.append(f'index flag {flag!r} (skip-worktree/assume-unchanged/…) is not '
                            f'supported: {path!r}')
        for attr in CONTENT_ATTRIBUTES:
            value = attrs.get(path, {}).get(attr)
            if value is not None and value != 'unset':
                problems.append(f'gitattribute {attr}={value} may filter/normalise content '
                                f'(unsupported): {path!r}')
        _, blob = git('cat-file', 'blob', dst_oid)
        staged_sha = hashlib.sha256(blob).hexdigest()
        if staged_sha != e['sha256']:
            problems.append(f'staged content sha256 {staged_sha[:12]}… != approved '
                            f'{e["sha256"][:12]}… ({e["role"]}): {path!r}')
        try:
            st = os.lstat(repo / path)
        except OSError:
            problems.append(f'worktree file missing after staging: {path!r}')
            continue
        if not stat.S_ISREG(st.st_mode):
            problems.append(f'worktree path is not a regular file: {path!r}')
            continue
        work_mode = '100755' if st.st_mode & stat.S_IXUSR else '100644'
        if work_mode != dst_mode:
            problems.append(f'worktree mode {work_mode} != staged {dst_mode}: {path!r}')
        if hashlib.sha256((repo / path).read_bytes()).hexdigest() != staged_sha:
            problems.append(f'worktree content differs from the staged blob: {path!r}')
    facts = {'head': head, 'expected_paths': len(expected), 'staged_changes': len(changed),
             'entries': len(entries), 'own_outputs': len(own), 'unmerged': len(unmerged)}
    if v2:
        facts['schema'] = MANIFEST_SCHEMA_V2
        facts['operations'] = {op: sum(1 for e in entries if e['operation'] == op)
                               for op in ENTRY_V2_KEYS}
    return (MISMATCH if problems else PASS), problems, facts


def removal_problems(git, repo, path, e, change):
    """V2 delete / move source: absent from the index and the worktree, HEAD entry as approved."""
    status, src_mode, _, src_oid, _ = change
    role = e['role']
    if status != 'D':
        return [f'approved {role} but the index still holds the path ({status}): {path!r}']
    if src_mode in SPECIAL_MODES:
        return [f'{SPECIAL_MODES[src_mode]} entry is not supported: {path!r}']
    out = []
    if src_oid != e['baseline_blob']:
        out.append(f'HEAD blob {src_oid} != approved baseline_blob ({role}): {path!r}')
    if src_mode != e['baseline_mode']:
        out.append(f'HEAD mode {src_mode} != approved baseline_mode ({role}): {path!r}')
    _, blob = git('cat-file', 'blob', src_oid)
    head_sha = hashlib.sha256(blob).hexdigest()
    if head_sha != e['baseline_sha256']:
        out.append(f'HEAD content sha256 {head_sha[:12]}… != approved baseline_sha256 '
                   f'{e["baseline_sha256"][:12]}… ({role}): {path!r}')
    if os.path.lexists(repo / path):
        out.append(f'worktree still has the {role} path (worktree differs from the index): '
                   f'{path!r}')
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--manifest', required=True)
    parser.add_argument('--seal', required=True)
    parser.add_argument('--seal-sha256', required=True)
    parser.add_argument('--repo', default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--git', default='git')
    parser.add_argument('--json-out')
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return INVALID_INPUT if exc.code else PASS
    git = Git(args.repo, args.git)
    try:
        code, problems, facts = verify(args, git)
    except Failure as exc:
        code, problems, facts = exc.code, [str(exc)], {}
    report = {'schema': VERDICT_SCHEMA, 'verdict': VERDICTS[code], 'exit': code,
              'problems': problems, 'facts': facts, 'git_commands': git.log}
    text = json.dumps(report, indent=1, ensure_ascii=False)
    print(text)
    if args.json_out:
        Path(args.json_out).write_text(text + '\n', encoding='utf-8')
    return code


if __name__ == '__main__':
    sys.exit(main())
