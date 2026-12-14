"""Validated STL model loading (binary and ASCII); independent of Qt."""
from pathlib import Path
import re

import numpy as np

from core.model_errors import ModelGeometryError, ModelInputError, ModelReadError
from core.unique_rows import first_rows, unique_rows


_NUMBER = r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?'
_VECTOR = rf'{_NUMBER}\s+{_NUMBER}\s+{_NUMBER}'
_SOLID = re.compile(r'\s*solid(?:[^\S\r\n]+[^\r\n]*)?(?:\r\n?|\n|$)', re.IGNORECASE)
_END_SOLID = re.compile(r'\s*endsolid(?:[^\S\r\n]+[^\r\n]*)?(?:\r\n?|\n|$)', re.IGNORECASE)
_FACET = re.compile(
    rf'\s*facet\s+normal\s+{_VECTOR}\s+outer\s+loop'
    rf'\s+vertex\s+({_VECTOR})\s+vertex\s+({_VECTOR})\s+vertex\s+({_VECTOR})'
    r'\s+endloop\s+endfacet\b', re.IGNORECASE)
_WHITESPACE = re.compile(r'\s*')


def _read_ascii_vertices(text):
    """Read complete solids and facets to avoid accepting a partial mesh."""
    coordinates = []
    position = _WHITESPACE.match(text).end()
    while position < len(text):
        solid = _SOLID.match(text, position)
        if solid is None:
            raise ModelInputError(
                'MALFORMED_STL', 'Hiányzó solid fejléc vagy váratlan adat az ASCII STL-ben.')
        position = solid.end()
        while True:
            facet = _FACET.match(text, position)
            if facet is None:
                break
            coordinates.extend(facet.groups())
            position = facet.end()
        end = _END_SOLID.match(text, position)
        if end is None:
            raise ModelInputError(
                'MALFORMED_STL', 'Hiányos háromszög vagy hiányzó endsolid az ASCII STL-ben.')
        position = _WHITESPACE.match(text, end.end()).end()
    return np.fromstring(' '.join(coordinates), sep=' ', dtype=float).reshape(-1, 3)


def load_stl(path):
    """Load a binary or ASCII STL, validate geometry and normalize Z=0.

    Refusals are typed (``core.model_errors``, all of them ``ValueError``):
    ``ModelInputError`` (not a readable STL), ``ModelReadError`` (file system; a missing
    file is ``FileNotFoundError``), ``ModelGeometryError`` (the geometry itself).
    """
    import trimesh
    from trimesh.exchange.stl import HeaderError, load_stl_binary
    from core.slicer import normalize_mesh_to_bed

    filename = Path(path)
    if filename.suffix.lower() != '.stl':
        raise ModelInputError('UNSUPPORTED_FILE_TYPE',
                              'Jelenleg STL (.stl) fájlt tudsz betölteni.')
    if not filename.is_file():
        raise FileNotFoundError(f'Nem találom a fájlt: {filename}')
    try:
        with filename.open('rb') as source:
            try:
                binary = load_stl_binary(source)
                vertices = np.asarray(binary.get('vertices', ()), dtype=float).reshape(-1, 3)
            except HeaderError:
                source.seek(0)
                vertices = _read_ascii_vertices(source.read().decode('utf-8-sig'))
    except OSError as exc:
        raise ModelReadError(f'Az STL fájl nem olvasható: {exc}') from exc
    except (ModelInputError, UnicodeDecodeError) as exc:
        raise ModelInputError('MALFORMED_STL', f'Az STL fájl nem olvasható: {exc}') from exc
    if not len(vertices):
        raise ModelGeometryError('EMPTY_MESH', 'Az STL fájl nem tartalmaz háromszögeket.')
    with np.errstate(over='ignore', invalid='ignore'):
        finite = np.isfinite(vertices).all() and np.isfinite(np.ptp(vertices, axis=0)).all()
    if not finite:
        raise ModelGeometryError(
            'NONFINITE_COORDINATE',
            'Az STL geometriája nem véges koordinátákat vagy méretet tartalmaz.')

    triangles = vertices.reshape(-1, 3, 3)
    edges = triangles[:, 1:] - triangles[:, :1]
    scales = np.max(np.abs(edges), axis=(1, 2), keepdims=True)
    # Scaling the edge vectors keeps the area test independent of mesh size.
    np.divide(edges, scales, out=edges, where=scales > 0)
    usable = np.any(np.cross(edges[:, 0], edges[:, 1]) != 0.0, axis=1)
    if not usable.any():
        raise ModelGeometryError(
            'ZERO_AREA_ONLY', 'Az STL fájl csak nulla területű háromszögeket tartalmaz.')
    vertices, indices = unique_rows(triangles[usable].reshape(-1, 3))
    faces = indices.reshape(-1, 3)
    kept = _kept_faces(faces)
    if not len(kept):
        raise ModelGeometryError(
            'EMPTY_MESH', 'Az STL háromszögei páronként kioltják egymást; nem marad felület.')
    faces = faces[kept]
    used = np.unique(faces)
    if len(used) < len(vertices):                   # only after cancelled fins
        vertices, faces = vertices[used], np.searchsorted(used, faces)
    if np.ptp(vertices[:, 2]) <= 0.0:
        raise ModelGeometryError(
            'ZERO_HEIGHT', 'Az STL magassága 0 mm; nem lehet térbeli rétegekre szeletelni.')
    mesh = trimesh.Trimesh(vertices=vertices, faces=faces, process=False)
    return normalize_mesh_to_bed(mesh)


def _kept_faces(faces):
    """Indices (ascending) of the faces to keep from the triangles over the same three vertices.

    Copies with the same winding are one face: the first one stays, as before. A face and its
    reversed copy (a zero-thickness fin) cancel: together they enclose nothing, and keeping only
    one of them would leave a hole in a closed surface. Of a group the surplus winding stays, as
    one face at the first place of that winding; a group whose windings balance stays out."""
    ordered = np.sort(faces, axis=1)
    _, group = unique_rows(ordered)
    # Winding against the sorted order: +1 for an even permutation of it, -1 for an odd one.
    a, b, c = faces.T
    sign = np.where((a < b).astype(int) + (b < c).astype(int) + (c < a).astype(int) == 2, 1, -1)
    net = np.zeros(group.max() + 1, dtype=np.intp)
    np.add.at(net, group, sign)
    candidate = np.flatnonzero(np.sign(net[group]) == sign)
    return np.sort(candidate[first_rows(group[candidate, None])])
