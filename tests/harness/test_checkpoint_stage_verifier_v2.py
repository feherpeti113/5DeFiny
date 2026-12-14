"""CHECKPOINT-04: schema V2 of scripts/verify_checkpoint_stage.py (add/modify/delete/move).

Every case builds its own disposable Git repository (no system/global Git configuration,
fixed identities), stages an approved change set with additions, modifications, deletions
and byte-identical moves, writes the V2 manifest and seal, pins the seal digest the way an
approved plan would, then runs the verifier as a subprocess and checks the exact exit code
and the reason. The real repository is never staged or touched. V1 behaviour is covered,
unchanged, by tests/harness/test_checkpoint_stage_verifier.py; the V1 cases here only check
that V1 and V2 files cannot be mixed and that V1 still rejects deletions.
"""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
VERIFIER = ROOT / 'scripts' / 'verify_checkpoint_stage.py'
PASS, MISMATCH, INVALID_INPUT, GIT_ERROR = 0, 1, 2, 3
M2, S2 = 'FIVEAXIS_CHECKPOINT_STAGE_MANIFEST_V2', 'FIVEAXIS_CHECKPOINT_STAGE_SEAL_V2'
M1, S1 = 'FIVEAXIS_CHECKPOINT_STAGE_MANIFEST_V1', 'FIVEAXIS_CHECKPOINT_STAGE_SEAL_V1'
REDIRECT = ('GIT_DIR', 'GIT_INDEX_FILE', 'GIT_WORK_TREE', 'GIT_OBJECT_DIRECTORY',
            'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_COMMON_DIR')


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Repo:
    """HEAD: README.md, tools/run.sh (755), docs/keep.md, legacy/old_instr.md, ARCH.md.
    Approved change set: modify README.md and tools/run.sh, add docs/new.md and an empty
    file, delete legacy/old_instr.md, move ARCH.md -> docs/ARCH.md (byte-identical)."""

    def __init__(self, base):
        self.dir = Path(base) / 'repo'
        self.dir.mkdir()
        env = {k: v for k, v in os.environ.items() if k not in REDIRECT
               and not k.startswith('GIT_CONFIG')}
        env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, HOME=str(base),
                   GIT_AUTHOR_NAME='fixture', GIT_AUTHOR_EMAIL='fixture@invalid',
                   GIT_COMMITTER_NAME='fixture', GIT_COMMITTER_EMAIL='fixture@invalid',
                   GIT_AUTHOR_DATE='2026-01-01T00:00:00Z',
                   GIT_COMMITTER_DATE='2026-01-01T00:00:00Z')
        self.env = env
        self.git('init', '-q', '-b', 'main', '.')
        self.base = {'README.md': (b'base readme\n', 0o644),
                     'tools/run.sh': (b'#!/bin/sh\necho run\n', 0o755),
                     'docs/keep.md': (b'keep\n', 0o644),
                     'legacy/old_instr.md': (b'old instruction\n', 0o644),
                     'ARCH.md': (b'architecture invariants\n', 0o644)}
        for rel, (data, mode) in self.base.items():
            self.write(rel, data, mode)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'c1')
        self.c1 = self.git('rev-parse', 'HEAD').strip()
        self.write('docs/second.md', b'second\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'c2')
        self.head = self.git('rev-parse', 'HEAD').strip()
        self.adds = {'docs/new.md': b'new document\n', 'docs/empty.txt': b''}
        self.modifies = {'README.md': (b'changed readme\n', '100644'),
                         'tools/run.sh': (b'#!/bin/sh\necho changed\n', '100755')}
        self.deletes = ['legacy/old_instr.md']
        self.moves = {'ARCH.md': 'docs/ARCH.md'}
        self.own = {'cp/report.md': b'report\n'}
        self.manifest_path, self.seal_path = 'cp/manifest.json', 'cp/manifest.seal'

    # --- plumbing
    def git(self, *args, check=True, stdin=None):
        p = subprocess.run(['git', '-C', str(self.dir), *args], env=self.env,
                           capture_output=True, input=stdin, check=False)
        if check and p.returncode:
            raise AssertionError(f'fixture git {args} failed: {p.stderr!r}')
        return p.stdout.decode('utf-8', 'surrogateescape')

    def write(self, rel, data, mode=0o644):
        p = self.dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        os.chmod(p, mode)

    def head_entry(self, rel):
        mode, _, oid = self.git('ls-tree', 'HEAD', '--', rel).split('\t')[0].split(' ')
        return mode, oid, sha(self.base[rel][0])

    # --- manifest
    def manifest(self):
        entries = [{'path': r, 'operation': 'add', 'sha256': sha(d), 'mode': '100644'}
                   for r, d in self.adds.items()]
        for r, (d, mode) in self.modifies.items():
            bmode, boid, _ = self.head_entry(r)
            entries.append({'path': r, 'operation': 'modify', 'sha256': sha(d), 'mode': mode,
                            'baseline_blob': boid, 'baseline_mode': bmode})
        for r in self.deletes:
            bmode, boid, bsha = self.head_entry(r)
            entries.append({'path': r, 'operation': 'delete', 'baseline_blob': boid,
                            'baseline_mode': bmode, 'baseline_sha256': bsha})
        for old, new in self.moves.items():
            bmode, boid, bsha = self.head_entry(old)
            entries.append({'path': new, 'operation': 'move', 'from_path': old, 'sha256': bsha,
                            'mode': bmode, 'baseline_blob': boid, 'baseline_mode': bmode,
                            'baseline_sha256': bsha})
        return {'schema': M2, 'checkpoint': 'FIXTURE', 'head': self.head,
                'manifest_path': self.manifest_path, 'seal_path': self.seal_path,
                'entries': sorted(entries, key=lambda e: e['path']),
                'own_outputs': [{'path': r, 'operation': 'add', 'sha256': sha(d),
                                 'mode': '100644'} for r, d in sorted(self.own.items())]}

    def build(self, mutate=None, seal_schema=S2, stage=True):
        """Apply the change set to the worktree, write manifest + seal, stage; return pin."""
        for r, d in self.adds.items():
            self.write(r, d)
        for r, (d, mode) in self.modifies.items():
            self.write(r, d, 0o755 if mode == '100755' else 0o644)
        for r in self.deletes:                    # idempotent: build() may run again
            (self.dir / r).unlink(missing_ok=True)
        for old, new in self.moves.items():
            self.write(new, self.base[old][0], self.base[old][1])
            (self.dir / old).unlink(missing_ok=True)
        for r, d in self.own.items():
            self.write(r, d)
        m = self.manifest()
        if mutate:
            mutate(m)
        self.manifest_bytes = json.dumps(m, indent=1, ensure_ascii=False).encode('utf-8')
        self.write(self.manifest_path, self.manifest_bytes)
        seal = {'schema': seal_schema, 'checkpoint': m['checkpoint'], 'head': m['head'],
                'manifest_path': self.manifest_path,
                'manifest_sha256': sha(self.manifest_bytes)}
        self.seal_bytes = json.dumps(seal, indent=1).encode('utf-8')
        self.write(self.seal_path, self.seal_bytes)
        self.pin = sha(self.seal_bytes)
        if stage:
            self.stage(self.all_paths())
        return self.pin

    def all_paths(self):
        return (list(self.adds) + list(self.modifies) + list(self.deletes)
                + [p for pair in self.moves.items() for p in pair] + list(self.own)
                + [self.manifest_path, self.seal_path])

    def stage(self, paths):
        """Present paths: `git add`; absent paths: `git rm --cached --ignore-unmatch` (a
        removal that is already staged no longer matches a `git add` pathspec)."""
        present = [p for p in paths if os.path.lexists(self.dir / p)]
        absent = [p for p in paths if p not in present]
        for argv, group in ((('add',), present),
                            (('rm', '-q', '--cached', '--ignore-unmatch'), absent)):
            if group:
                self.git('--literal-pathspecs', *argv, '--pathspec-from-file=-',
                         '--pathspec-file-nul',
                         stdin=b'\0'.join(p.encode('utf-8') for p in group) + b'\0')

    def verify(self, pin=None):
        argv = [sys.executable, '-E', '-B', str(VERIFIER), '--repo', str(self.dir),
                '--manifest', self.manifest_path, '--seal', self.seal_path,
                '--seal-sha256', pin or self.pin]
        p = subprocess.run(argv, env=self.env, capture_output=True, text=True, timeout=120)
        try:
            report = json.loads(p.stdout)
        except ValueError:
            report = {'problems': [], 'raw': p.stdout + p.stderr}
        return p.returncode, report


class StageVerifierV2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='stage-verifier-v2-')
        self.addCleanup(self.tmp.cleanup)
        self.repo = Repo(self.tmp.name)

    def expect(self, code, *needles, pin=None):
        got, report = self.repo.verify(pin)
        text = json.dumps(report, ensure_ascii=False)
        self.assertEqual(got, code, text)
        self.assertEqual(report.get('exit'), code, text)
        for needle in needles:
            self.assertTrue(any(needle in p for p in report['problems']), f'{needle!r}: {text}')
        return report

    # --- positive
    def test_exact_v2_change_set_passes(self):
        self.repo.build()
        report = self.expect(PASS)
        self.assertEqual(report['problems'], [])
        self.assertEqual(report['facts']['schema'], M2)
        self.assertEqual(report['facts']['operations'],
                         {'add': 2, 'modify': 2, 'delete': 1, 'move': 1})
        # 2 add + 2 modify + 1 delete + move (source + target) + own + manifest + seal
        self.assertEqual(report['facts']['staged_changes'], 10)

    def test_move_staged_with_git_mv_passes(self):
        self.repo.build(stage=False)
        self.repo.write('ARCH.md', self.repo.base['ARCH.md'][0])      # undo the file move …
        (self.repo.dir / 'docs/ARCH.md').unlink()
        self.repo.git('mv', 'ARCH.md', 'docs/ARCH.md')                  # … and let git move it
        self.repo.stage([p for p in self.repo.all_paths()
                         if p not in ('ARCH.md', 'docs/ARCH.md')])
        self.expect(PASS)

    # --- deletions
    def test_unapproved_deletion_fails(self):
        self.repo.build()
        self.repo.git('rm', '-q', '--', 'docs/keep.md')
        self.expect(MISMATCH, "unexpected staged change (deletion): 'docs/keep.md'")

    def test_approved_deletion_not_staged_fails(self):
        self.repo.build()
        self.repo.git('reset', '-q', '--', 'legacy/old_instr.md')
        self.expect(MISMATCH, "expected deletion is not staged: 'legacy/old_instr.md'")

    def test_deletion_left_in_worktree_fails(self):
        self.repo.build()
        self.repo.write('legacy/old_instr.md', b'old instruction\n')
        self.expect(MISMATCH, "worktree still has the deletion path")

    def test_deletion_with_wrong_baseline_fails(self):
        for key, value, needle in (
                ('baseline_blob', '0' * 40, 'HEAD blob'),
                ('baseline_sha256', 'f' * 64, 'HEAD content sha256'),
                ('baseline_mode', '100755', 'HEAD mode 100644 != approved baseline_mode')):
            with self.subTest(key=key):
                def mutate(m, key=key, value=value):
                    next(e for e in m['entries'] if e['operation'] == 'delete')[key] = value
                tmp = tempfile.TemporaryDirectory(prefix='stage-verifier-v2-')
                self.addCleanup(tmp.cleanup)
                self.repo = Repo(tmp.name)
                self.repo.build(mutate)
                self.expect(MISMATCH, needle)

    def test_deletion_of_a_path_absent_at_head_fails(self):
        def mutate(m):
            m['entries'].append({'path': 'legacy/never.md', 'operation': 'delete',
                                 'baseline_blob': '1' * 40, 'baseline_mode': '100644',
                                 'baseline_sha256': '2' * 64})
        self.repo.build(mutate)
        self.expect(MISMATCH, "approved deletion is not at HEAD: 'legacy/never.md'")

    def test_approved_addition_staged_as_deletion_fails(self):
        self.repo.build()
        self.repo.git('rm', '-q', '--cached', '--', 'README.md')
        self.expect(MISMATCH, "approved as modify but staged as a deletion: 'README.md'")

    # --- moves / renames
    def test_unapproved_rename_fails(self):
        self.repo.build()
        self.repo.git('mv', 'docs/keep.md', 'docs/kept.md')
        self.expect(MISMATCH, "unexpected staged change (deletion): 'docs/keep.md'",
                    "unexpected staged change (addition): 'docs/kept.md'")

    def test_move_to_another_target_fails(self):
        self.repo.build()
        self.repo.git('mv', 'docs/ARCH.md', 'docs/OTHER.md')
        self.expect(MISMATCH, "unexpected staged change (addition): 'docs/OTHER.md'",
                    "expected move target is not staged: 'docs/ARCH.md'")

    def test_move_source_still_in_index_fails(self):
        self.repo.build()
        self.repo.git('reset', '-q', '--', 'ARCH.md')
        self.expect(MISMATCH, "expected move source is not staged: 'ARCH.md'")

    def test_move_source_left_in_worktree_fails(self):
        self.repo.build()
        self.repo.write('ARCH.md', b'architecture invariants\n')
        self.expect(MISMATCH, "worktree still has the move source path")

    def test_moved_content_changed_after_approval_fails(self):
        self.repo.build()
        self.repo.write('docs/ARCH.md', b'architecture invariants, edited\n')
        self.repo.stage(['docs/ARCH.md'])
        self.expect(MISMATCH, "(move target): 'docs/ARCH.md'",
                    "!= move source blob")

    def test_move_from_a_path_absent_at_head_fails(self):
        def mutate(m):
            e = next(e for e in m['entries'] if e['operation'] == 'move')
            e['from_path'] = 'NOT_AT_HEAD.md'
        self.repo.build(mutate)
        self.expect(MISMATCH, "approved move source is not at HEAD: 'NOT_AT_HEAD.md'",
                    "unexpected staged change (deletion): 'ARCH.md'")

    # --- hashes, extra / missing paths
    def test_wrong_hashes_fail(self):
        cases = (
            (lambda m: next(e for e in m['entries'] if e['path'] == 'docs/new.md')
             .update(sha256='a' * 64), "staged content sha256", "(entry): 'docs/new.md'"),
            (lambda m: next(e for e in m['entries'] if e['path'] == 'README.md')
             .update(baseline_blob='b' * 40), "HEAD blob", "approved baseline_blob: 'README.md'"),
            (lambda m: next(e for e in m['entries'] if e['path'] == 'README.md')
             .update(baseline_mode='100755'), "HEAD mode 100644 != approved baseline_mode",
             "'README.md'"),
            (lambda m: m['own_outputs'][0].update(sha256='c' * 64), "staged content sha256",
             "(own_output): 'cp/report.md'"))
        for i, (mutate, *needles) in enumerate(cases):
            with self.subTest(case=i):
                tmp = tempfile.TemporaryDirectory(prefix='stage-verifier-v2-')
                self.addCleanup(tmp.cleanup)
                self.repo = Repo(tmp.name)
                self.repo.build(mutate)
                self.expect(MISMATCH, *needles)

    def test_extra_path_fails(self):
        self.repo.build()
        self.repo.write('docs/unapproved.md', b'x\n')
        self.repo.stage(['docs/unapproved.md'])
        self.expect(MISMATCH, "unexpected staged change (addition): 'docs/unapproved.md'")

    def test_missing_paths_fail(self):
        self.repo.build()
        self.repo.git('reset', '-q', '--', 'docs/new.md', 'cp/report.md')
        self.expect(MISMATCH, "expected entry is not staged: 'docs/new.md'",
                    "expected own_output is not staged: 'cp/report.md'")

    def test_worktree_changed_after_staging_fails(self):
        self.repo.build()
        (self.repo.dir / 'docs/ARCH.md').write_bytes(b'edited after git add\n')
        self.expect(MISMATCH, "worktree content differs from the staged blob: 'docs/ARCH.md'")

    # --- seal / approval chain
    def test_seal_mismatches_are_rejected(self):
        old_pin = self.repo.build()
        self.repo.write(self.repo.manifest_path, self.repo.manifest_bytes + b'\n')
        self.repo.stage([self.repo.manifest_path])
        self.expect(INVALID_INPUT, 'manifest changed after sealing')
        self.repo.write(self.repo.manifest_path, self.repo.manifest_bytes)
        self.repo.write(self.repo.seal_path, self.repo.seal_bytes + b' ')
        self.repo.stage([self.repo.manifest_path, self.repo.seal_path])
        self.expect(INVALID_INPUT, 'seal digest differs from the approved')
        self.repo.deletes.append('docs/keep.md')       # widened scope, consistently resealed
        self.repo.build()
        self.expect(INVALID_INPUT, 'seal digest differs from the approved', pin=old_pin)

    def test_mixed_schema_versions_are_rejected(self):
        self.repo.build(seal_schema=S1)
        self.expect(INVALID_INPUT, f'seal: schema {S1!r} != {S2}')
        tmp = tempfile.TemporaryDirectory(prefix='stage-verifier-v2-')
        self.addCleanup(tmp.cleanup)
        self.repo = Repo(tmp.name)
        self.repo.build(lambda m: m.update(schema=M1), seal_schema=S2)
        self.expect(INVALID_INPUT)               # V1 parser: delete/move are unknown there

    def test_v1_manifest_still_rejects_deletion_operations(self):
        def as_v1(m):
            m['schema'] = M1
            m['entries'] = [{'path': 'legacy/old_instr.md', 'operation': 'delete',
                             'sha256': 'a' * 64, 'mode': '100644'}]
        self.repo.build(as_v1, seal_schema=S1)
        self.expect(INVALID_INPUT, "unknown operation 'delete'")

    # --- schema
    def test_v2_schema_violations_are_rejected(self):
        def first(m, op):
            return next(e for e in m['entries'] if e['operation'] == op)

        def own_as_delete(m):
            m['own_outputs'][0] = {'path': 'cp/report.md', 'operation': 'delete',
                                   'baseline_blob': '1' * 40, 'baseline_mode': '100644',
                                   'baseline_sha256': '2' * 64}
        cases = (
            (lambda m: first(m, 'modify').pop('baseline_blob'), 'for modify; exactly'),
            (lambda m: first(m, 'delete').update(sha256='a' * 64), 'for delete; exactly'),
            (lambda m: first(m, 'add').update(extra=1), 'for add; exactly'),
            (lambda m: first(m, 'add').update(operation='rename'), "unknown operation 'rename'"),
            (own_as_delete, "unknown operation 'delete'"),
            (lambda m: first(m, 'move').update(sha256='d' * 64), 'not byte- and mode-identical'),
            (lambda m: first(m, 'move').update(mode='100755'), 'not byte- and mode-identical'),
            (lambda m: first(m, 'move').update(from_path='../ARCH.md'), '(from_path)'),
            (lambda m: first(m, 'move').update(from_path='legacy/old_instr.md'),
             'duplicate path'),
            (lambda m: m['entries'].append(dict(first(m, 'add'), path='DOCS/NEW.md')),
             'case-insensitive clash'),
            (lambda m: first(m, 'delete').update(baseline_sha256='XYZ'),
             'malformed baseline_sha256'),
            (lambda m: first(m, 'delete').update(baseline_mode='120000'),
             'unsupported baseline_mode'),
            (lambda m: first(m, 'modify').update(baseline_blob='HEAD'), 'malformed baseline_blob'))
        for i, (mutate, needle) in enumerate(cases):
            with self.subTest(case=i, needle=needle):
                tmp = tempfile.TemporaryDirectory(prefix='stage-verifier-v2-')
                self.addCleanup(tmp.cleanup)
                self.repo = Repo(tmp.name)
                self.repo.build(mutate)
                self.expect(INVALID_INPUT, needle)


if __name__ == '__main__':
    unittest.main()
