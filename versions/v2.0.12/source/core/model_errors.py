"""GEOMETRY-CLOSEOUT-02: what an error of a model workflow says, and about what.

Only an explicit type decides; a bare ``ValueError`` says nothing about a model.

GEOMETRY  the model was read and its geometry is refused: ``ModelGeometryError`` whose codes are
          all in ``GEOMETRY_CODES``, or ``ContourTopologyError`` (a section or perimeter).
          Expected; the only category that may become geometric knowledge.
INPUT     the file is not a usable STL file (``ModelInputError``). Expected.
IO        the file system (``OSError``).
STORAGE   the knowledge store (``KnowledgeStoreError``, ``sqlite3.Error``).
PROGRAM   everything else: unexpected.
"""

import sqlite3

GEOMETRY, INPUT, IO, STORAGE, PROGRAM = 'GEOMETRY', 'INPUT', 'IO', 'STORAGE', 'PROGRAM'
CATEGORIES = (GEOMETRY, INPUT, IO, STORAGE, PROGRAM)

# The codes that describe a model. Codes of a broken caller (INVALID_ARRAY, INVALID_FACE_INDEX,
# MESH_DATA_GEOMETRY_MISMATCH of geometry_preprocess) are not here: they are program errors.
GEOMETRY_CODES = frozenset({
    'EMPTY_MESH', 'NONFINITE_COORDINATE', 'ZERO_AREA_ONLY', 'ZERO_HEIGHT',        # mesh_io
    'NONFINITE_EXTENT', 'DEGENERATE_EXTENT', 'COORDINATE_PRECISION_INSUFFICIENT',  # preprocess
    'NO_EXTRUDING_SEGMENTS'})                                                      # batch_slice


class ModelGeometryError(ValueError):
    """The geometry of a model is refused; ``codes`` say why."""

    def __init__(self, codes, message):
        self.codes = (codes,) if isinstance(codes, str) else tuple(codes)
        super().__init__(message)


class ModelInputError(ValueError):
    """The file is not a usable STL file (type or content); nothing is known of a geometry."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


class ModelReadError(OSError, ValueError):
    """The file could not be read. Also a ``ValueError``, as ``load_stl`` raised before."""


def geometry_codes(error):
    """The verified codes of a refused model geometry, else ``()``."""
    if isinstance(error, ModelGeometryError) and GEOMETRY_CODES.issuperset(error.codes):
        return error.codes
    return ()


def category(error):
    """The category of an exception (see the module text)."""
    from core.slicing.geometry_knowledge import KnowledgeStoreError
    from core.slicing.planar_contours import ContourTopologyError
    if isinstance(error, (KnowledgeStoreError, sqlite3.Error)):
        return STORAGE
    if geometry_codes(error) or isinstance(error, ContourTopologyError):
        return GEOMETRY
    if isinstance(error, ModelInputError):
        return INPUT
    if isinstance(error, OSError):
        return IO
    return PROGRAM
