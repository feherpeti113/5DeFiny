"""FiveAxis Slicer v2.0.10 core package."""

# Reuse the existing, tested slicer/path modules from the project root while
# keeping the v2.0.10 mechanical package first on the import path.
from pathlib import Path

_legacy_core = Path(__file__).resolve().parents[4] / 'core'
if _legacy_core.is_dir():
    __path__.append(str(_legacy_core))
