"""Content identities for prepared triangle meshes and their calculation contexts."""

import hashlib
import json
import math
from pathlib import Path
import re
import struct

import numpy as np


REPRESENTATION_VERSION = 'FIVEAXIS_MESH_REPRESENTATION_V1'
GEOMETRY_VERSION = 'FIVEAXIS_MESH_GEOMETRY_V1'
CONTEXT_VERSION = 'FIVEAXIS_MODEL_CONTEXT_V1'

_VERTEX_DTYPE = np.dtype('<f8')
_FACE_DTYPE = np.dtype('<i8')
_CHECK_BLOCK_ROWS = 65_536
_ORDERED_HASH_BLOCK_ROWS = 8_192
_FILE_BLOCK_BYTES = 1 << 20
_SHA256_PATTERN = re.compile(r'[0-9a-f]{64}')


class ModelIdentityError(ValueError):
    """An input cannot be associated with the model identity required for a calculation."""

    def __init__(self, status, expected, actual):
        self.status = status
        self.expected = expected
        self.actual = actual
        self.diagnostics = {'status': status, 'expected': expected, 'actual': actual}
        super().__init__(f'Model identity {status} (expected {expected!r}, actual {actual!r})')


def is_sha256(value):
    """Return whether value is a complete lowercase SHA-256 hex digest."""
    return isinstance(value, str) and _SHA256_PATTERN.fullmatch(value) is not None


def mesh_arrays(vertices, faces):
    """Validate mesh arrays and normalize to little-endian C-order float64 and int64."""
    vertices = np.asarray(vertices)
    faces = np.asarray(faces)
    if vertices.ndim != 2 or vertices.shape[1] != 3 or len(vertices) == 0:
        raise ValueError('Mesh vertices must have nonempty shape (N, 3)')
    if faces.ndim != 2 or faces.shape[1] != 3:
        raise ValueError('Mesh faces must have shape (M, 3)')
    if vertices.dtype.kind not in 'fiu':
        raise ValueError('Mesh vertices must contain real coordinates')
    if faces.dtype.kind not in 'iu':
        raise ValueError('Mesh face indices must be integers')
    if faces.size and (int(faces.min()) < 0 or int(faces.max()) >= len(vertices)):
        raise ValueError('Mesh face index is outside the vertex array')

    # Reject data that cannot be represented exactly by the declared coordinate
    # format. Smaller binary floats and at most 32-bit integers convert exactly.
    with np.errstate(over='ignore', invalid='ignore'):
        normalized_vertices = np.ascontiguousarray(vertices, dtype=_VERTEX_DTYPE)
        check_roundtrip = (vertices.dtype.itemsize > 8 or
                           (vertices.dtype.kind in 'iu' and vertices.dtype.itemsize > 4))
        for start in range(0, len(vertices), _CHECK_BLOCK_ROWS):
            stop = start + _CHECK_BLOCK_ROWS
            block = normalized_vertices[start:stop]
            if not np.isfinite(block).all():
                raise ValueError('Mesh coordinates must be finite float64 values')
            if check_roundtrip and not np.array_equal(
                    block.astype(vertices.dtype), vertices[start:stop]):
                raise ValueError('Mesh coordinates cannot be represented exactly as float64')
    return normalized_vertices, np.ascontiguousarray(faces, dtype=_FACE_DTYPE)


def _mesh_sha256(version, vertices, faces, *, face_order=None):
    digest = hashlib.sha256(version.encode('ascii') + b'\0')
    for array, order in ((vertices, None), (faces, face_order)):
        digest.update(array.dtype.str.encode('ascii') + b'\0')
        digest.update(struct.pack('<QQ', *array.shape))
        # Update directly from the normalized buffer without making a second
        # full-size bytes object. Some memoryview implementations reject a cast
        # on an array with a zero-sized axis.
        if order is not None:
            for start in range(0, len(order), _ORDERED_HASH_BLOCK_ROWS):
                rows = array[order[start:start + _ORDERED_HASH_BLOCK_ROWS]]
                digest.update(memoryview(rows).cast('B'))
        elif array.size:
            digest.update(memoryview(array).cast('B'))
    return digest.hexdigest()


def representation_sha256(mesh):
    """Hash the normalized ordered vertex and triangle arrays, including signed zero."""
    vertices, faces = mesh_arrays(mesh.vertices, mesh.faces)
    return _mesh_sha256(REPRESENTATION_VERSION, vertices, faces)


def geometry_sha256(mesh):
    """Hash lexically ordered vertices and cyclically normalized oriented triangles.

    Identical coordinates sort stably, so unmerged duplicate vertices keep their
    indexed distinctions. Face multiplicity is preserved, including duplicates.
    """
    vertices, faces = mesh_arrays(mesh.vertices, mesh.faces)
    order = np.lexsort((vertices[:, 2], vertices[:, 1], vertices[:, 0]))
    canonical_vertices = vertices[order]
    canonical_vertices[canonical_vertices == 0.0] = 0.0

    indices = np.empty(len(vertices), dtype=_FACE_DTYPE)
    indices[order] = np.arange(len(vertices), dtype=_FACE_DTYPE)
    remapped = indices[faces]
    a, b, c = remapped.T
    # Select the lexicographically smallest cyclic rotation, preserving winding.
    # When the first indices tie, the next index suffices to break the tie.
    second = ((b < a) | ((b == a) & (c < b))) & ((b < c) | ((b == c) & (c < a)))
    third = ((c < a) | ((c == a) & (a < b))) & ((c < b) | ((c == b) & (a < c)))
    remapped[second] = remapped[second][:, (1, 2, 0)]
    remapped[third] = remapped[third][:, (2, 0, 1)]
    order = np.lexsort((remapped[:, 2], remapped[:, 1], remapped[:, 0]))
    return _mesh_sha256(GEOMETRY_VERSION, canonical_vertices, remapped, face_order=order)


def _exact_json(value):
    """Encode JSON values with exact, collision-free numeric type tags."""
    if value is None:
        return ['null']
    if isinstance(value, (bool, np.bool_)):
        return ['bool', bool(value)]
    if isinstance(value, (int, np.integer)):
        return ['int', int(value)]
    if isinstance(value, (float, np.floating)):
        binary64 = float(value)
        if not math.isfinite(binary64) or binary64 != value:
            raise ValueError('Model context numbers must be finite exact float64 values')
        return ['float', binary64.hex()]
    if isinstance(value, str):
        return ['string', value]
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise ValueError('Model context object keys must be strings')
        return ['object', [[key, _exact_json(value[key])] for key in sorted(value)]]
    if isinstance(value, np.ndarray):
        return _exact_json(value.tolist())
    if isinstance(value, (list, tuple)):
        return ['array', [_exact_json(item) for item in value]]
    raise ValueError(f'Unsupported model context value type: {type(value).__name__}')


def context_sha256(representation_hash, *, unit='mm', transform=None, parameters=None):
    """Bind an ordered mesh identity to explicit units, transform and settings."""
    if not is_sha256(representation_hash):
        raise ValueError('Model context requires a complete representation SHA-256')
    if not isinstance(unit, str) or not unit.strip():
        raise ValueError('Model context requires a nonempty unit string')
    payload = [CONTEXT_VERSION, representation_hash, unit,
               _exact_json(transform), _exact_json(parameters)]
    encoded = json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(',', ':'))
    return hashlib.sha256(encoded.encode('ascii')).hexdigest()


def file_sha256(path):
    """Hash source bytes independently of file name and decoded model geometry."""
    digest = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(_FILE_BLOCK_BYTES), b''):
            digest.update(block)
    return digest.hexdigest()
