#!/usr/bin/env python3
"""Export the active v2.0.12 source tree into a reviewable ZIP."""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path


SOURCE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = SOURCE_ROOT.parents[2]
VERSION_FILE = SOURCE_ROOT.parent / 'VERSION'
DEFAULT_OUTPUT = PROJECT_ROOT / 'FiveAxis_v2.0.12_Source.zip'
EXPORT_LOG_NAME = 'export.log'
SOURCE_SUFFIXES = {
    '.py', '.md', '.txt', '.json', '.yaml', '.yml', '.toml', '.qss',
}
SKIP_DIRS = {'__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache'}
# v2.0.12: the source tree is self-contained (core/slicer.py, path.py, mesh_io.py,
# runtime_log.py live in core/), so nothing is added from the repository root.
RUNTIME_DEPENDENCIES = ()
SENSITIVE_KEY_PARTS = (
    'password', 'passwd', 'token', 'secret', 'credential', 'authorization',
    'cookie', 'serial', 'api_key', 'private_key',
)


def _source_files():
    for path in sorted(SOURCE_ROOT.rglob('*')):
        if not path.is_file() or path.name == EXPORT_LOG_NAME:
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(SOURCE_ROOT).parts):
            continue
        if path.suffix.lower() in SOURCE_SUFFIXES:
            yield path


def _runtime_files():
    """Yield legacy-root modules imported through the active core package."""
    for relative in RUNTIME_DEPENDENCIES:
        path = PROJECT_ROOT / relative
        if not path.is_file():
            raise FileNotFoundError(f'Hiányzó futási függőség: {path}')
        yield path


def _latest_runtime_log():
    paths = sorted((PROJECT_ROOT / 'logs').glob('slicer_runtime_*.log'))
    legacy = PROJECT_ROOT / 'logs' / 'slicer_runtime.log'
    return paths[-1] if paths else (legacy if legacy.is_file() else None)


def _sanitize_runtime_value(value, key=''):
    if any(part in key.lower() for part in SENSITIVE_KEY_PARTS):
        return '<REDACTED>'
    if isinstance(value, dict):
        return {name: _sanitize_runtime_value(item, name)
                for name, item in value.items()}
    if isinstance(value, list):
        return [_sanitize_runtime_value(item, key) for item in value]
    if isinstance(value, str):
        return re.sub(r'/(?:Users|private|var|tmp)/[^\s"]+', '<PATH>', value)
    return value


def _sanitize_runtime_log(path):
    lines = []
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        try:
            payload = json.loads(line)
        except (TypeError, ValueError):
            lines.append('<UNPARSED_RUNTIME_LINE>')
            continue
        lines.append(json.dumps(_sanitize_runtime_value(payload),
                                ensure_ascii=False))
    return '\n'.join(lines) + ('\n' if lines else '')


def _export_log(entries, output, runtime_entry=None):
    lines = [
        'FiveAxis Slicer v2.0.12 source export log',
        f'created_utc={datetime.now(timezone.utc).isoformat(timespec="seconds")}',
        f'source=versions/v2.0.12/source',
        f'archive={output.name}',
        f'files_included={len(entries)}',
        'runtime_dependencies=core/slicer.py,core/path.py,core/mesh_io.py,core/runtime_log.py',
        f'runtime_log_attached={runtime_entry or "none"}',
        '',
        '[included_files]',
    ]
    lines.extend(f'- {entry}' for entry in entries)
    return '\n'.join(lines) + '\n'


def create_archive(output=DEFAULT_OUTPUT, runtime_log=None):
    """Create the source ZIP and return its path."""
    output = Path(output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    entries = []
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
                prefix='.FiveAxis_v2.0.12_Source_', suffix='.tmp',
                dir=output.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
        with zipfile.ZipFile(
                temporary_path, 'w', compression=zipfile.ZIP_DEFLATED,
                compresslevel=6) as archive:
            archive.write(VERSION_FILE, 'VERSION')
            entries.append('VERSION')
            for path in _source_files():
                relative = path.relative_to(SOURCE_ROOT).as_posix()
                archive.write(path, relative)
                entries.append(relative)
            for path in _runtime_files():
                relative = path.relative_to(PROJECT_ROOT).as_posix()
                archive.write(path, relative)
                entries.append(relative)
            runtime_path = (_latest_runtime_log() if runtime_log == 'latest'
                            else (Path(runtime_log).expanduser().resolve()
                                  if runtime_log else None))
            runtime_entry = None
            if runtime_path is not None and runtime_path.is_file():
                runtime_entry = f'runtime/{runtime_path.name}'
                archive.writestr(runtime_entry,
                                 _sanitize_runtime_log(runtime_path).encode('utf-8'))
                entries.append(runtime_entry)
            archive.writestr(
                EXPORT_LOG_NAME,
                _export_log(entries, output, runtime_entry).encode('utf-8'),
            )
        os.replace(temporary_path, output)
        temporary_path = None
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except OSError:
                pass
    print(f'ZIP: {output}')
    print(f'Becsomagolt forrásfájlok: {len(entries)}')
    print(f'Exportnapló: {EXPORT_LOG_NAME}')
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='FiveAxis Slicer v2.0.12 aktív forrás ZIP készítése.')
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT,
                        help='Kimeneti ZIP fájl.')
    parser.add_argument(
        '--runtime-log', nargs='?', const='latest',
        help='A legutóbbi vagy megadott slicer_runtime log csatolása, '
             'érzékeny mezők törlésével.')
    args = parser.parse_args(argv)
    create_archive(args.output, args.runtime_log)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
