#!/usr/bin/env python3
"""Create a source review ZIP or a full FiveAxis Slicer project ZIP.

This script uses only the Python standard library and never edits project
files.  Configuration files are copied into the archive only after sensitive
key/value lines have been redacted.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
import re
import stat
import tempfile
import zipfile
from pathlib import Path


DEFAULT_MAX_SIZE = 1_000_000
OUTPUT_NAME = 'FiveAxis_Source.zip'
FULL_OUTPUT_NAME = 'FiveAxis_Full.zip'
EXPORT_LOG_NAME = 'export.log'
EXPORT_TEMP_PREFIX = '.FiveAxis_export_'
RUNTIME_LOG_NAME = 'slicer_runtime.log'
LOG_DIR_NAME = 'logs'
RUNTIME_LOG_RE = re.compile(r'^slicer_runtime_\d+\.log$')
PROJECT_EXPORT_RE = re.compile(
    r'^FiveAxis_(?:v\d+(?:\.\d+)*_)?(?:Source|Full)\.zip$', re.IGNORECASE)

SOURCE_SUFFIXES = {
    '.py', '.js', '.ts', '.html', '.css', '.json', '.yaml', '.yml', '.toml',
    '.md', '.txt', '.cfg', '.ini', '.ui', '.qss',
    '.glsl', '.vert', '.frag', '.geom', '.comp', '.tesc', '.tese',
    '.hlsl', '.shader', '.wgsl', '.metal',
}

LOCAL_DIR_NAMES = {
    '.git', '.venv', '.venv-dev', 'venv', 'node_modules', 'site-packages',
    '__pycache__',
    '.cache', 'cache', '.pytest_cache', '.mypy_cache', '.ruff_cache', '.tox',
    '.eggs', 'htmlcov', 'coverage',
}

SKIP_DIR_NAMES = LOCAL_DIR_NAMES | {
    'build', 'dist', 'generated',
    'generated_files', 'output', 'outputs', 'artifacts', 'logs',
}

SKIP_FILE_NAMES = {
    '.ds_store',
    OUTPUT_NAME.lower(),
}

SENSITIVE_FILE_PARTS = (
    '.env', 'credentials', 'credential', 'secret', 'secrets', 'private_key',
    'id_rsa', 'id_ed25519', 'token', 'auth',
)

CONFIG_SUFFIXES = {'.cfg', '.ini', '.yaml', '.yml', '.toml', '.json', '.qss'}

SENSITIVE_KEYS = (
    'password', 'passwd', 'passphrase', 'token', 'api_key', 'apikey',
    'access_token', 'refresh_token', 'client_secret', 'secret_key', 'secret',
    'private_key', 'credential', 'credentials', 'authorization', 'cookie',
    'canbus_uuid', 'serial',
)

SENSITIVE_KEY_RE = re.compile(
    r'(?i)(?P<key>password|passwd|passphrase|token|api[_-]?key|apikey|'
    r'access[_-]?token|refresh[_-]?token|client[_-]?secret|secret[_-]?key|'
    r'secret|private[_-]?key|credential|credentials|authorization|cookie|'
    r'canbus[_-]?uuid|serial)\s*[:=]')

SECRET_TOKEN_PATTERNS = (
    re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----'),
    re.compile(r'\bAKIA[0-9A-Z]{16}\b'),
    re.compile(r'\bgh[pousr]_[A-Za-z0-9_]{20,}\b'),
    re.compile(r'\bsk-[A-Za-z0-9_-]{20,}\b'),
    re.compile(r'\bxox[baprs]-[A-Za-z0-9-]{20,}\b'),
    re.compile(r'\bAIza[0-9A-Za-z_-]{20,}\b'),
)


def is_sensitive_filename(path: Path) -> bool:
    name = path.name.lower()
    if name in SKIP_FILE_NAMES or name.startswith('.env'):
        return True
    return any(part in name for part in SENSITIVE_FILE_PARTS)


def redact_config(text: str) -> str:
    """Redact known secret-like values while preserving config structure."""
    redacted = []
    for line in text.splitlines(keepends=True):
        match = SENSITIVE_KEY_RE.search(line)
        if not match:
            redacted.append(line)
            continue
        prefix = line[:match.end()]
        remainder = line[match.end():]
        newline = '\n' if remainder.endswith('\n') else ''
        remainder = remainder[:-1] if newline else remainder
        comment = ''
        for marker in ('#', ';'):
            position = remainder.find(marker)
            if position >= 0:
                comment = remainder[position:]
                remainder = remainder[:position]
                break
        comma = ',' if remainder.rstrip().endswith(',') else ''
        quote = '"' if remainder.strip().startswith('"') else (
            "'" if remainder.strip().startswith("'") else '')
        if comma:
            remainder = remainder.rstrip()[:-1]
        spacing = ' ' if remainder and remainder[0].isspace() else ''
        redacted.append(prefix + spacing + quote + '<REDACTED>' + quote
                        + comma + comment + newline)
    return ''.join(redacted)


def contains_known_secret(text: str) -> bool:
    return any(pattern.search(text) for pattern in SECRET_TOKEN_PATTERNS)


def iter_runtime_logs(directory: Path):
    """Yield regular legacy and numbered slicer logs from one directory."""
    if directory.is_symlink():
        return
    for path in directory.glob('slicer_runtime*.log'):
        if (path.is_file() and not path.is_symlink()
                and (path.name == RUNTIME_LOG_NAME
                     or RUNTIME_LOG_RE.fullmatch(path.name))):
            yield path


def read_runtime_summary(root: Path):
    """Return the latest slicer session summary, when one is available."""
    for directory in (root / LOG_DIR_NAME, root):
        runtime_path = max(
            iter_runtime_logs(directory),
            key=lambda path: (-1 if path.name == RUNTIME_LOG_NAME
                              else int(path.stem.rsplit('_', 1)[-1])),
            default=None,
        )
        if runtime_path is not None:
            break
    else:
        return None
    latest_started = None
    try:
        with runtime_path.open(encoding='utf-8', errors='replace') as stream:
            for line in stream:
                try:
                    payload = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(payload, dict):
                    continue
                if payload.get('event') == 'session_started':
                    latest_started = payload
                elif payload.get('event') == 'session_finished':
                    return payload
    except OSError:
        return None
    if latest_started and latest_started.get('started_utc'):
        try:
            started = datetime.fromisoformat(latest_started['started_utc'])
            now = datetime.now(timezone.utc)
            latest_started = dict(latest_started)
            latest_started['timestamp_utc'] = now.isoformat(timespec='seconds')
            latest_started['duration_seconds'] = round(
                (now - started).total_seconds(), 6)
            latest_started['reason'] = 'export_snapshot'
        except (TypeError, ValueError):
            pass
    return latest_started


def build_export_log(root: Path, output: Path, max_size: int | None,
                     included: list[str], skipped: list[tuple[str, str]],
                     *, full: bool = False) -> str:
    """Return a portable, self-contained description of one ZIP export."""
    mode = 'full' if full else 'source'
    size_label = 'unlimited' if max_size is None else max_size
    lines = [
        f'FiveAxis Slicer {mode} export log',
        f'created_utc={datetime.now(timezone.utc).isoformat(timespec="seconds")}',
        f'project={root.name}',
        f'archive={output.name}',
        f'export_mode={mode}',
        f'max_file_size_bytes={size_label}',
        f'{"files_included" if full else "source_files_included"}={len(included)}',
        f'files_skipped={len(skipped)}',
        '',
        '[included_files]' if full else '[included_source_files]',
    ]
    lines.extend(f'- {relative}' for relative in sorted(included))
    lines.extend(('', '[skipped_files]'))
    for relative, reason in sorted(skipped):
        safe_reason = ' '.join(str(reason).splitlines())
        lines.append(f'- {relative}: {safe_reason}')
    runtime = read_runtime_summary(root)
    lines.extend(('', '[slicer_runtime]'))
    if runtime is None:
        lines.append('available=false')
    else:
        lines.append('available=true')
        if runtime.get('started_utc'):
            lines.append(f'started_utc={runtime["started_utc"]}')
        if runtime.get('timestamp_utc'):
            lines.append(f'finished_utc={runtime["timestamp_utc"]}')
        if runtime.get('duration_seconds') is not None:
            lines.append(f'total_runtime_seconds={runtime["duration_seconds"]}')
        if runtime.get('reason'):
            lines.append(f'finish_reason={runtime["reason"]}')
    return '\n'.join(lines) + '\n'


def iter_candidates(root: Path, output: Path, *, full: bool = False):
    """Yield project files and the reason for each intentional omission."""
    output = output.resolve()
    excluded_dirs = LOCAL_DIR_NAMES | {'.claude'} if full else SKIP_DIR_NAMES
    if not full:
        # The source walk prunes logs, but retains the slicer sessions.
        for path in sorted(iter_runtime_logs(root / LOG_DIR_NAME)):
            if path != output:
                yield path, None
    for current, directories, files in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        walk_dirs = []
        for name in sorted(directories):
            directory = current_path / name
            if name.lower() in excluded_dirs or directory.is_symlink():
                if full:
                    yield directory, 'local metadata, cache or symlink directory'
            else:
                walk_dirs.append(name)
        directories[:] = walk_dirs
        for name in sorted(files):
            path = current_path / name
            if path == output or (name.startswith(EXPORT_TEMP_PREFIX)
                                  and path.suffix == '.tmp'):
                continue
            if path.is_symlink():
                if full:
                    yield path, 'symlink'
                continue
            if full and current_path == root:
                if name.lower() == EXPORT_LOG_NAME:
                    yield path, 'replaced by the new export manifest'
                    continue
                if PROJECT_EXPORT_RE.fullmatch(name):
                    yield path, 'previous project export'
                    continue
            if name.lower() in {'.ds_store', '.git'}:
                yield path, 'local metadata'
                continue
            if is_sensitive_filename(path):
                yield path, 'sensitive filename'
                continue
            if full or path.name == RUNTIME_LOG_NAME or RUNTIME_LOG_RE.fullmatch(path.name):
                yield path, None
                continue
            if (path.suffix.lower() not in SOURCE_SUFFIXES
                    and name not in {'VERSION', 'requirements-dev-macos.lock'}):
                if path.suffix.lower() in {'.zip', '.mp4', '.mov', '.avi',
                                           '.mkv', '.stl', '.obj', '.png',
                                           '.jpg', '.jpeg', '.gif', '.webp'}:
                    yield path, 'binary/media/generated asset'
                continue
            yield path, None


def create_archive(root: Path, output: Path, max_size: int | None = None,
                   *, full: bool = False) -> int:
    root = root.resolve()
    output = output.resolve()
    if not root.is_dir():
        raise ValueError(f'Projektkönyvtár nem található: {root}')
    if max_size is None and not full:
        max_size = DEFAULT_MAX_SIZE
    if max_size is not None and max_size <= 0:
        raise ValueError('A --max-size értékének pozitívnak kell lennie.')

    included = []
    skipped = []
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
                prefix=EXPORT_TEMP_PREFIX, suffix='.tmp', dir=output.parent,
                delete=False) as temporary:
            temp_path = Path(temporary.name)
        with zipfile.ZipFile(temp_path, 'w', compression=zipfile.ZIP_DEFLATED,
                             compresslevel=6) as archive:
            for path, reason in iter_candidates(root, output, full=full):
                relative = path.relative_to(root).as_posix()
                if reason:
                    skipped.append((relative, reason))
                    continue
                try:
                    metadata = path.lstat()
                except OSError as exc:
                    if full:
                        raise
                    skipped.append((relative, f'stat hiba: {exc}'))
                    continue
                if not stat.S_ISREG(metadata.st_mode):
                    skipped.append((relative, 'not a regular file'))
                    continue
                size = metadata.st_size
                if max_size is not None and size > max_size:
                    skipped.append((relative, f'{size} byte > {max_size} byte'))
                    continue
                try:
                    if path.suffix.lower() in CONFIG_SUFFIXES:
                        text = path.read_text(encoding='utf-8', errors='replace')
                        text = redact_config(text)
                        if contains_known_secret(text):
                            skipped.append((relative, 'ismert titokminta'))
                            continue
                        archive.writestr(relative, text.encode('utf-8'))
                    else:
                        archive.write(path, relative)
                    included.append(relative)
                except (OSError, UnicodeError, zipfile.BadZipFile) as exc:
                    if full:
                        raise
                    skipped.append((relative, f'beolvasási hiba: {exc}'))
            archive.writestr(
                EXPORT_LOG_NAME,
                build_export_log(root, output, max_size, included, skipped, full=full),
            )
            included.append(EXPORT_LOG_NAME)
        os.replace(temp_path, output)
        temp_path = None
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except OSError:
                pass

    print(f'ZIP: {output}')
    print(f'Méret: {output.stat().st_size:,} byte')
    print(f'Becsomagolt fájlok: {len(included)}')
    print(f'Exportnapló: {EXPORT_LOG_NAME}')
    print(f'Kihagyott fájlok: {len(skipped)}')
    if skipped:
        print('\nKihagyások:')
        for relative, reason in skipped:
            print(f'  - {relative}: {reason}')
    return len(included)


def main() -> int:
    parser = argparse.ArgumentParser(
        description='FiveAxis Slicer forráskód vagy teljes projekt ZIP készítése.')
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parent,
                        help='Projekt gyökérkönyvtára (alapértelmezés: ez a fájl mappája).')
    parser.add_argument('--output', type=Path,
                        help=f'Kimeneti ZIP ({OUTPUT_NAME} vagy {FULL_OUTPUT_NAME}).')
    parser.add_argument('--full', action='store_true',
                        help='Teljes projekt a futási naplókkal és eredményekkel.')
    parser.add_argument('--max-size', type=int,
                        help=f'Maximális fájlméret byte-ban (forrás: {DEFAULT_MAX_SIZE}, '
                             'teljes: korlátlan).')
    args = parser.parse_args()
    root = args.root.resolve()
    default_name = FULL_OUTPUT_NAME if args.full else OUTPUT_NAME
    output = args.output if args.output is not None else root / default_name
    create_archive(root, output, args.max_size, full=args.full)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
