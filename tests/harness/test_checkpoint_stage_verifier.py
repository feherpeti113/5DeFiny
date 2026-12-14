"""VERIFY-FIX-01: scripts/verify_checkpoint_stage.py against disposable Git repositories.

Every case builds its own temporary repository (fixed author/committer, no system or global
Git configuration), stages a change set, writes the manifest and the seal, pins the seal
digest the way an approved plan would, then runs the verifier as a subprocess and checks the
exact exit code and the reason. The real repository is never staged or touched.

OriginalHelperTests reproduces the false passes of the original CHECKPOINT-04 helper
(headless_results/checkpoint_04/probes/verify_staged.py, copied byte-identically into the
temporary repository, hash pinned) and shows that the new verifier rejects the same states.
"""

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unicodedata
import unittest

ROOT = Path(__file__).resolve().parents[2]
VERIFIER = ROOT / 'scripts' / 'verify_checkpoint_stage.py'
ORIGINAL_HELPER = ROOT / 'headless_results' / 'checkpoint_04' / 'probes' / 'verify_staged.py'
ORIGINAL_HELPER_SHA256 = '0030806d26bbbec16ea7d77366fd5617514f50b11c157026508237ae4b1e868d'
PASS, MISMATCH, INVALID_INPUT, GIT_ERROR = 0, 1, 2, 3
EMPTY_BLOB = 'e69de29bb2d1d6434b8b29ae775ad8c2e48c5391'
REDIRECT = ('GIT_DIR', 'GIT_INDEX_FILE', 'GIT_WORK_TREE', 'GIT_OBJECT_DIRECTORY',
            'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_NAMESPACE', 'GIT_COMMON_DIR')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git_env(home):
    env = {k: v for k, v in os.environ.items() if k not in REDIRECT
           and not k.startswith('GIT_CONFIG')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, HOME=str(home),
               GIT_AUTHOR_NAME='fixture', GIT_AUTHOR_EMAIL='fixture@invalid',
               GIT_COMMITTER_NAME='fixture', GIT_COMMITTER_EMAIL='fixture@invalid',
               GIT_AUTHOR_DATE='2026-01-01T00:00:00Z', GIT_COMMITTER_DATE='2026-01-01T00:00:00Z')
    return env


class Repo:
    """A disposable repository with two commits and a staged, approved change set."""

    def __init__(self, base, unusual=False):
        self.dir = Path(base) / 'repo'
        self.dir.mkdir()
        self.env = git_env(base)
        self.git('init', '-q', '-b', 'main', '.')
        self.write('README.md', b'base readme\n')
        self.write('docs/old.md', b'old\n')
        self.write('tools/run.sh', b'#!/bin/sh\necho run\n', mode=0o755)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'c1')
        self.c1 = self.git('rev-parse', 'HEAD').strip()
        self.write('docs/second.md', b'second commit\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', 'c2')
        self.head = self.git('rev-parse', 'HEAD').strip()
        self.entries = {
            'README.md': (b'changed readme\n', 'modify', '100644'),
            'docs/new.md': (b'new document\n', 'add', '100644'),
            'docs/empty.txt': (b'', 'add', '100644'),
            'tools/run.sh': (b'#!/bin/sh\necho changed\n', 'modify', '100755'),
        }
        if unusual:
            self.entries.update({
                'docs/sp ő ékezet.md': (b'unicode and spaces\n', 'add', '100644'),
                'docs/tab\tname.md': (b'tab\n', 'add', '100644'),
                'docs/nl\nname.md': (b'newline\n', 'add', '100644'),
            })
        self.listing_path = 'cp/stage_paths.txt'         # the stage path list (own output)
        self.own = {'cp/report.md': (b'report\n', 'add', '100644'),
                    'cp/empty_own.txt': (b'', 'add', '100644')}
        self.manifest_path, self.seal_path = 'cp/manifest.json', 'cp/manifest.seal'

    def git(self, *args, check=True, stdin=None):
        p = subprocess.run(['git', '-C', str(self.dir), *args], env=self.env,
                           capture_output=True, input=stdin, check=False)
        if check and p.returncode:
            raise AssertionError(f'fixture git {args} failed: {p.stderr!r}')
        return p.stdout.decode('utf-8', 'surrogateescape')

    def write(self, rel, data, mode=0o644):
        p = self.dir / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.is_symlink():
            p.unlink()
        p.write_bytes(data)
        os.chmod(p, mode)

    def blob(self, rel):
        return self.git('rev-parse', f'HEAD:{rel}').strip()

    def entry(self, rel, data, op, mode, baseline=True):
        e = {'path': rel, 'operation': op, 'sha256': sha(data), 'mode': mode}
        if op == 'modify' and baseline:
            e['baseline_blob'] = self.blob(rel)
        return e

    def build(self, head=None, mutate_manifest=None, stage=True):
        """Write the change set, manifest and seal; stage; return the approved seal digest."""
        for rel, (data, _, mode) in self.entries.items():
            self.write(rel, data, 0o755 if mode == '100755' else 0o644)
        listing = '\n'.join(sorted(set(self.entries) | set(self.own) | {
            self.listing_path, self.manifest_path, self.seal_path})) + '\n'
        self.own[self.listing_path] = (listing.encode('utf-8'), 'add', '100644')
        for rel, (data, _, mode) in self.own.items():
            self.write(rel, data)
        manifest = {'schema': 'FIVEAXIS_CHECKPOINT_STAGE_MANIFEST_V1',
                    'checkpoint': 'FIXTURE', 'head': head or self.head,
                    'manifest_path': self.manifest_path, 'seal_path': self.seal_path,
                    'entries': [self.entry(r, *v) for r, v in sorted(self.entries.items())],
                    'own_outputs': [self.entry(r, *v) for r, v in sorted(self.own.items())]}
        if mutate_manifest:
            mutate_manifest(manifest)
        self.manifest_bytes = json.dumps(manifest, indent=1, ensure_ascii=False).encode('utf-8')
        self.write(self.manifest_path, self.manifest_bytes)
        seal = {'schema': 'FIVEAXIS_CHECKPOINT_STAGE_SEAL_V1', 'checkpoint': 'FIXTURE',
                'head': manifest['head'], 'manifest_path': self.manifest_path,
                'manifest_sha256': sha(self.manifest_bytes)}
        self.seal_bytes = json.dumps(seal, indent=1).encode('utf-8')
        self.write(self.seal_path, self.seal_bytes)
        self.pin = sha(self.seal_bytes)          # approved digest, obtained before staging
        if stage:
            self.stage(list(self.entries) + list(self.own)
                       + [self.manifest_path, self.seal_path])
        return self.pin

    def stage(self, paths):
        self.git('add', '--pathspec-from-file=-', '--pathspec-file-nul',
                 stdin=b'\0'.join(p.encode('utf-8') for p in paths) + b'\0')

    def verify(self, pin=None, extra=(), env=None, git=None):
        argv = [sys.executable, '-E', '-B', str(VERIFIER), '--repo', str(self.dir),
                '--manifest', self.manifest_path, '--seal', self.seal_path,
                '--seal-sha256', pin or self.pin, *extra]
        if git:
            argv += ['--git', git]
        p = subprocess.run(argv, env=env or self.env, capture_output=True, text=True,
                           timeout=120)
        try:
            report = json.loads(p.stdout)
        except ValueError:
            report = {'problems': [], 'raw': p.stdout + p.stderr}
        return p.returncode, report


class StageVerifierTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='stage-verifier-')
        self.addCleanup(self.tmp.cleanup)
        self.repo = Repo(self.tmp.name)

    def expect(self, code, needle=None, **kw):
        got, report = self.repo.verify(**kw)
        text = json.dumps(report, ensure_ascii=False)
        self.assertEqual(got, code, text)
        self.assertEqual(report.get('exit'), code, text)
        if needle:
            self.assertTrue(any(needle in p for p in report['problems']), text)
        return report

    # --- positive
    def test_exact_valid_index_passes(self):
        self.repo.build()
        report = self.expect(PASS)
        self.assertEqual(report['verdict'], 'PASS')
        self.assertEqual(report['problems'], [])
        self.assertTrue(all(c['exit'] == 0 for c in report['git_commands']))

    def test_empty_valid_candidate_and_own_output_pass(self):
        self.repo.build()
        staged = self.repo.git('ls-files', '-s', '--', 'docs/empty.txt', 'cp/empty_own.txt')
        self.assertEqual(staged.count(EMPTY_BLOB), 2, staged)
        self.expect(PASS)

    def test_unusual_filenames_pass(self):
        tmp = tempfile.TemporaryDirectory(prefix='stage-verifier-')
        self.addCleanup(tmp.cleanup)
        repo = Repo(tmp.name, unusual=True)
        repo.build()
        code, report = repo.verify()
        self.assertEqual(code, PASS, report)
        self.assertEqual(report['facts']['entries'], 7)

    # --- own outputs / ordinary paths
    def test_omitted_own_output_fails(self):
        self.repo.build(stage=False)
        self.repo.stage([p for p in list(self.repo.entries) + list(self.repo.own)
                         + [self.repo.manifest_path, self.repo.seal_path]
                         if p != 'cp/report.md'])
        self.expect(MISMATCH, "expected own_output is not staged: 'cp/report.md'")

    def test_altered_own_output_fails(self):
        self.repo.build()
        self.repo.write('cp/report.md', b'report, edited after approval\n')
        self.repo.stage(['cp/report.md'])
        self.expect(MISMATCH, 'staged content sha256')

    def test_altered_stage_path_list_fails(self):
        self.repo.build()
        self.repo.write('cp/stage_paths.txt', b'README.md\n')
        self.repo.stage(['cp/stage_paths.txt'])
        self.expect(MISMATCH, "(own_output): 'cp/stage_paths.txt'")

    def test_extra_path_fails(self):
        self.repo.build()
        self.repo.write('docs/unapproved.md', b'x\n')
        self.repo.stage(['docs/unapproved.md'])
        self.expect(MISMATCH, "unexpected staged change (addition): 'docs/unapproved.md'")

    def test_missing_ordinary_path_fails(self):
        self.repo.build()
        self.repo.git('reset', '-q', '--', 'docs/new.md')
        self.expect(MISMATCH, "expected entry is not staged: 'docs/new.md'")

    def test_stale_manifest_fails(self):
        self.repo.build()
        self.repo.write('README.md', b'changed again after the manifest\n')
        self.repo.stage(['README.md'])
        self.expect(MISMATCH, "(entry): 'README.md'")

    # --- seal / manifest integrity
    def test_manifest_changed_after_sealing_is_rejected(self):
        self.repo.build()
        self.repo.write(self.repo.manifest_path, self.repo.manifest_bytes + b'\n')
        self.repo.stage([self.repo.manifest_path])
        self.expect(INVALID_INPUT, 'manifest changed after sealing')

    def test_changed_seal_is_rejected_by_the_external_pin(self):
        self.repo.build()
        self.repo.write(self.repo.seal_path, self.repo.seal_bytes + b' ')
        self.repo.stage([self.repo.seal_path])
        self.expect(INVALID_INPUT, 'seal digest differs from the approved')

    def test_resealed_manifest_without_new_approval_is_rejected(self):
        old_pin = self.repo.build()
        self.repo.entries['docs/new.md'] = (b'swapped content\n', 'add', '100644')
        self.repo.build()                    # attacker rebuilds manifest + seal consistently
        self.expect(INVALID_INPUT, 'seal digest differs from the approved', pin=old_pin)

    def test_staged_manifest_must_equal_verified_bytes(self):
        self.repo.build()
        self.repo.write(self.repo.manifest_path, b'{}')       # stage other bytes …
        self.repo.stage([self.repo.manifest_path])
        self.repo.write(self.repo.manifest_path, self.repo.manifest_bytes)   # … restore file
        self.expect(MISMATCH, "(manifest): 'cp/manifest.json'")

    def test_unpinned_or_malformed_approval_digest_is_rejected(self):
        self.repo.build()
        self.expect(INVALID_INPUT, '--seal-sha256 must be', pin='0' * 63)
        self.expect(INVALID_INPUT, '--seal-sha256 must be', pin='A' * 64)

    # --- schema
    def test_duplicate_entry_is_rejected(self):
        self.repo.build(mutate_manifest=lambda m: m['entries'].append(dict(m['entries'][0])))
        self.expect(INVALID_INPUT, 'duplicate path')

    def test_case_insensitive_clash_is_rejected(self):
        def clash(m):
            e = dict(m['entries'][0])
            e['path'] = e['path'].upper()
            m['entries'].append(e)
        self.repo.build(mutate_manifest=clash)
        self.expect(INVALID_INPUT, 'case-insensitive clash')

    def test_malformed_digest_unknown_operation_and_mode_are_rejected(self):
        for mutate, needle in (
                (lambda m: m['entries'][0].update(sha256='ABC'), 'malformed sha256'),
                (lambda m: m['entries'][0].update(operation='delete'), 'unknown operation'),
                (lambda m: m['entries'][0].update(operation='rename'), 'unknown operation'),
                (lambda m: m['entries'][0].update(mode='120000'), 'unsupported mode'),
                (lambda m: m['own_outputs'][0].update(sha256=None), 'malformed sha256'),
                (lambda m: m['entries'][0].update(extra=1), 'keys'),
                (lambda m: m.update(entries='README.md'), 'entries must be a list'),
                (lambda m: m.update(schema='FIVEAXIS_CHECKPOINT_STAGE_MANIFEST_V0'), 'schema'),
                (lambda m: m.update(head='HEAD'), 'head must be 40')):
            with self.subTest(needle=needle):
                self.repo.build(mutate_manifest=mutate)
                self.expect(INVALID_INPUT, needle)

    def test_traversal_and_absolute_paths_are_rejected(self):
        for bad in ('../outside.md', '/etc/passwd', 'docs/../README.md', 'docs//x.md',
                    './README.md', '.git/config', 'docs\\x.md',
                    unicodedata.normalize('NFD', 'docs/ő.md')):
            with self.subTest(path=bad):
                self.repo.build(mutate_manifest=lambda m: m['entries'][0].update(path=bad))
                self.expect(INVALID_INPUT, 'manifest.entries')

    def test_malformed_json_is_rejected(self):
        self.repo.build()
        for data, needle in ((b'{"schema": 1, "schema": 2}', 'duplicate JSON key'),
                             (b'{"x": NaN}', 'non-finite'), (b'\xff\xfe', 'not valid UTF-8'),
                             (b'[]', 'keys must be exactly')):
            with self.subTest(needle=needle):
                self.repo.write(self.repo.manifest_path, data)
                seal = dict(json.loads(self.repo.seal_bytes), manifest_sha256=sha(data))
                seal_bytes = json.dumps(seal).encode()
                self.repo.write(self.repo.seal_path, seal_bytes)
                self.expect(INVALID_INPUT, needle, pin=sha(seal_bytes))

    def test_missing_arguments_exit_invalid_input(self):
        self.repo.build()
        p = subprocess.run([sys.executable, '-E', '-B', str(VERIFIER), '--repo',
                            str(self.repo.dir), '--manifest', self.repo.manifest_path,
                            '--seal', self.repo.seal_path], capture_output=True, text=True,
                           env=self.repo.env, timeout=60)
        self.assertEqual(p.returncode, INVALID_INPUT, p.stdout + p.stderr)

    # --- HEAD / git
    def test_wrong_head_fails(self):
        self.repo.build(head=self.repo.c1)
        self.expect(MISMATCH, f'the manifest was approved on {self.repo.c1}')

    def test_git_failure_is_an_error_not_an_empty_blob(self):
        self.repo.build()
        fake = Path(self.tmp.name) / 'failing-git'
        fake.write_text('#!/bin/sh\necho "fatal: simulated" >&2\nexit 128\n')
        fake.chmod(0o755)
        self.expect(GIT_ERROR, 'exited 128', git=str(fake))

    def test_corrupt_object_store_for_an_empty_blob_is_a_git_error(self):
        self.repo.build()
        obj = self.repo.dir / '.git' / 'objects' / EMPTY_BLOB[:2] / EMPTY_BLOB[2:]
        self.assertTrue(obj.is_file())
        obj.chmod(0o644)
        obj.unlink()
        self.expect(GIT_ERROR, 'cat-file blob')

    def test_git_environment_redirection_is_rejected(self):
        self.repo.build()
        self.expect(INVALID_INPUT, 'GIT_INDEX_FILE',
                    env={**self.repo.env, 'GIT_INDEX_FILE': str(self.repo.dir / '.git/index')})

    def test_not_the_repository_top_level_is_rejected(self):
        self.repo.build()
        argv = [sys.executable, '-E', '-B', str(VERIFIER), '--repo', str(self.repo.dir / 'docs'),
                '--manifest', self.repo.manifest_path, '--seal', self.repo.seal_path,
                '--seal-sha256', self.repo.pin]
        p = subprocess.run(argv, env=self.repo.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, INVALID_INPUT, p.stdout)

    # --- modes, links, deletions, renames, conflicts, flags
    def test_staged_mode_drift_fails(self):
        self.repo.build()
        self.repo.git('update-index', '--chmod=+x', '--', 'docs/new.md')
        self.expect(MISMATCH, "staged mode 100755 != approved 100644: 'docs/new.md'")

    def test_worktree_mode_drift_after_stage_fails(self):
        self.repo.build()
        os.chmod(self.repo.dir / 'docs/new.md', 0o755)
        self.expect(MISMATCH, "worktree mode 100755 != staged 100644: 'docs/new.md'")

    def test_changed_worktree_after_stage_fails(self):
        self.repo.build()
        (self.repo.dir / 'README.md').write_bytes(b'edited after git add\n')
        self.expect(MISMATCH, "worktree content differs from the staged blob: 'README.md'")

    def test_symlink_is_rejected(self):
        self.repo.build()
        link = self.repo.dir / 'docs' / 'new.md'
        link.unlink()
        link.symlink_to('old.md')
        self.repo.stage(['docs/new.md'])
        self.expect(MISMATCH, "symlink entry is not supported: 'docs/new.md'")

    def test_extra_symlink_is_rejected(self):
        self.repo.build()
        (self.repo.dir / 'docs' / 'link.md').symlink_to('old.md')
        self.repo.stage(['docs/link.md'])
        self.expect(MISMATCH, "unexpected staged change (addition): 'docs/link.md'")

    def test_deletion_is_rejected(self):
        self.repo.build()
        self.repo.git('rm', '-q', '--cached', '--', 'docs/old.md')
        self.expect(MISMATCH, "unexpected staged change (deletion): 'docs/old.md'")

    def test_rename_is_rejected(self):
        self.repo.build()
        self.repo.git('mv', 'docs/old.md', 'docs/renamed.md')
        report = self.expect(MISMATCH, "unexpected staged change (deletion): 'docs/old.md'")
        self.assertTrue(any("(addition): 'docs/renamed.md'" in p for p in report['problems']))

    def test_conflict_entries_are_rejected(self):
        self.repo.build()
        oid = self.repo.git('rev-parse', ':docs/new.md').strip()
        self.repo.git('rm', '-q', '--cached', '--', 'docs/new.md')
        info = ''.join(f'100644 {oid} {s}\tdocs/new.md\n' for s in (1, 2, 3))
        self.repo.git('update-index', '--index-info', stdin=info.encode())
        self.expect(MISMATCH, "unmerged (conflict) entry: 'docs/new.md'")

    def test_intent_to_add_entry_is_rejected(self):
        self.repo.build()
        self.repo.git('rm', '-q', '--cached', '--', 'docs/empty.txt')
        self.repo.git('add', '-N', '--', 'docs/empty.txt')
        self.expect(MISMATCH, "intent-to-add?): 'docs/empty.txt'")

    def test_submodule_entry_is_rejected(self):
        self.repo.build()
        self.repo.git('update-index', '--add', '--cacheinfo', f'160000,{self.repo.c1},vendor/sub')
        self.expect(MISMATCH, "unexpected staged change (addition): 'vendor/sub'")
        self.repo.git('update-index', '--force-remove', '--', 'docs/new.md')
        self.repo.git('update-index', '--add', '--cacheinfo', f'160000,{self.repo.c1},docs/new.md')
        self.expect(MISMATCH, "submodule (gitlink) entry is not supported: 'docs/new.md'")

    def test_skip_worktree_flag_is_rejected(self):
        self.repo.build()
        self.repo.git('update-index', '--skip-worktree', '--', 'docs/new.md')
        self.expect(MISMATCH, "index flag 'S'")

    def test_content_filters_and_normalisation_are_rejected(self):
        self.repo.build()
        (self.repo.dir / '.gitattributes').write_text('docs/new.md filter=lfs text\n')
        report = self.expect(MISMATCH, "gitattribute filter=lfs")
        self.assertTrue(any('gitattribute text=set' in p for p in report['problems']))
        (self.repo.dir / '.gitattributes').unlink()
        self.repo.git('config', 'core.autocrlf', 'true')
        self.expect(MISMATCH, 'core.autocrlf=true')


class OriginalHelperTests(unittest.TestCase):
    """The CHECKPOINT-04 helper's false passes, reproduced in a temporary repository."""

    def setUp(self):
        self.assertTrue(ORIGINAL_HELPER.is_file(), f'historical fixture missing: '
                        f'{ORIGINAL_HELPER} (cannot reproduce; this is not a pass)')
        data = ORIGINAL_HELPER.read_bytes()
        self.assertEqual(sha(data), ORIGINAL_HELPER_SHA256, 'original helper changed')
        self.tmp = tempfile.TemporaryDirectory(prefix='stage-original-')
        self.addCleanup(self.tmp.cleanup)
        self.repo = Repo(self.tmp.name)
        helper = self.repo.dir / 'headless_results/checkpoint_04/probes/verify_staged.py'
        helper.parent.mkdir(parents=True)
        helper.write_bytes(data)
        self.helper = helper
        # the original helper's inputs (its manifest.json and stage_paths.txt) describe the
        # same candidates; every staged non-candidate path is listed in stage_paths.txt
        self.repo.listing_path = 'headless_results/checkpoint_04/stage_paths.txt'
        self.repo.own = {'headless_results/checkpoint_04/report.md': (b'report\n', 'add',
                                                                      '100644')}

    def build(self):
        candidates = [{'path': r, 'sha256': sha(d)} for r, (d, _, _) in self.repo.entries.items()]
        old_manifest = json.dumps({'candidates': candidates}, indent=1).encode()
        self.repo.own['headless_results/checkpoint_04/manifest.json'] = (old_manifest, 'add',
                                                                         '100644')
        return self.repo.build()

    def original(self):
        p = subprocess.run([sys.executable, '-E', '-B', str(self.helper)], cwd=str(self.repo.dir),
                           env=self.repo.env, capture_output=True, text=True, timeout=120)
        return p.returncode, p.stdout + p.stderr

    def test_baseline_both_accept_the_exact_index(self):
        self.build()
        code, out = self.original()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.repo.verify()[0], PASS)

    def test_false_pass_1_altered_own_output(self):
        self.build()
        self.repo.write('headless_results/checkpoint_04/report.md', b'altered after approval\n')
        self.repo.stage(['headless_results/checkpoint_04/report.md'])
        code, out = self.original()
        self.assertEqual(code, 0, f'original helper no longer passes this state: {out}')
        self.assertEqual(self.repo.verify()[0], MISMATCH)

    def test_false_pass_2_omitted_own_output(self):
        self.build()
        self.repo.git('reset', '-q', '--', 'headless_results/checkpoint_04/report.md')
        code, out = self.original()
        self.assertEqual(code, 0, f'original helper no longer passes this state: {out}')
        self.assertEqual(self.repo.verify()[0], MISMATCH)

    def test_false_pass_3_failed_git_read_of_an_empty_candidate(self):
        self.build()
        obj = self.repo.dir / '.git' / 'objects' / EMPTY_BLOB[:2] / EMPTY_BLOB[2:]
        obj.chmod(0o644)
        obj.unlink()
        code, out = self.original()
        self.assertEqual(code, 0, f'original helper no longer passes this state: {out}')
        self.assertEqual(self.repo.verify()[0], GIT_ERROR)

    def test_original_false_fail_on_unusual_filenames(self):
        self.repo.entries['docs/sp ő.md'] = (b'x\n', 'add', '100644')
        self.build()
        code, out = self.original()
        self.assertEqual(code, 1, out)                 # quoted --name-only path: not a candidate
        self.assertIn('not a candidate', out)
        self.assertEqual(self.repo.verify()[0], PASS)


if __name__ == '__main__':
    unittest.main()
