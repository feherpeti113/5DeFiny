"""Repository-root ``core`` package (compatibility layer).

The shared slicer modules here (``mesh_io``, ``path``, ``slicer``, ``runtime_log``) serve the
older version folders only: v2.0.11 appends this directory to its own ``core`` package.
Since v2.0.12 the active source is self-contained (``versions/v<VERSION>/source/core``).

When ``core`` is imported from the repository root (the pipeline tests in ``tests/``, root
tools), the ACTIVE version's ``core`` directory is searched first, so those tests exercise
the active source and not these legacy copies.
"""
from pathlib import Path as _Path

_ROOT = _Path(__file__).resolve().parents[1]
try:
    _ACTIVE = (_ROOT / 'versions' / ('v' + (_ROOT / 'VERSION').read_text(
        encoding='utf-8').strip()) / 'source' / 'core')
except OSError:
    _ACTIVE = None
if _ACTIVE is not None and _ACTIVE.is_dir() and str(_ACTIVE) not in __path__:
    __path__.insert(0, str(_ACTIVE))
