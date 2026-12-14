#!/usr/bin/env python3
"""Export the active v2.0.7 source tree into a reviewable ZIP."""
from __future__ import annotations

import argparse
import os
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path


SOURCE_ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT = SOURCE_ROOT.parents[2] / 'FiveAxis_v2.0.7_Source.zip'
EXPORT_LOG_NAME = 'export.log'
SOURCE_SUFFIXES = {
    '.py', '.md', '.txt', '.json', '.yaml', '.yml', '.toml', '.qss',
}
SKIP_DIRS = {'__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache'}


def _source_files():
    for path in sorted(SOURCE_ROOT.rglob('*')):
        if not path.is_file() or path.name == EXPORT_LOG_NAME:
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(SOURCE_ROOT).parts):
            continue
        if path.suffix.lower() in SOURCE_SUFFIXES:
            yield path


def _export_log(entries, output):
    lines = [
        'FiveAxis Slicer v2.0.7 source export log',
        f'created_utc={datetime.now(timezone.utc).isoformat(timespec="seconds")}',
        f'source=versions/v2.0.7/source',
        f'archive={output.name}',
        f'files_included={len(entries)}',
        '',
        '[included_files]',
    ]
    lines.extend(f'- {entry}' for entry in entries)
    return '\n'.join(lines) + '\n'


def create_archive(output=DEFAULT_OUTPUT):
    """Create the source ZIP and return its path."""
    output = Path(output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    entries = []
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
                prefix='.FiveAxis_v2.0.7_Source_', suffix='.tmp',
                dir=output.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
        with zipfile.ZipFile(
                temporary_path, 'w', compression=zipfile.ZIP_DEFLATED,
                compresslevel=6) as archive:
            for path in _source_files():
                relative = path.relative_to(SOURCE_ROOT).as_posix()
                archive.write(path, relative)
                entries.append(relative)
            archive.writestr(
                EXPORT_LOG_NAME,
                _export_log(entries, output).encode('utf-8'),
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
        description='FiveAxis Slicer v2.0.7 aktív forrás ZIP készítése.')
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT,
                        help='Kimeneti ZIP fájl.')
    args = parser.parse_args(argv)
    create_archive(args.output)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
