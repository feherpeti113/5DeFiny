"""FiveAxis Slicer v2.0.11 core package."""

from pathlib import Path

# The full project shares slicer modules through its root core directory.
# The standalone source export already includes them in this package.
_source = Path(__file__).resolve().parents[1]
if _source.name == 'source' and _source.parent.parent.name == 'versions':
    _shared_core = _source.parent.parent.parent / 'core'
    if _shared_core.is_dir():
        __path__.append(str(_shared_core))
