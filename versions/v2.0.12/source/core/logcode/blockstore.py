"""LOG-CODE-01 – lossless, coded, columnar block container (``.fxcb``).

File layout (little endian)::

    MAGIC(8) | u32 format | u32 header_len | header JSON | u32 crc(header)
    block*   : b'FXBK' | u32 hdr_len | u32 crc(hdr) | hdr JSON | payload
    footer   : a block of kind 'footer' (zlib JSON: every block offset + header)
    trailer  : b'FXCBEND!' | u64 footer_offset | u32 crc(offset)

* Every block is self-describing (table, kind, rows, codec, first / last key,
  per-column min/max zone map) and carries a CRC of its header, of its page
  directory and of every page. A file without a valid trailer is an
  interrupted save: the reader scans the blocks, keeps every intact one,
  reports the rest.
* Inside a block, pages of ``page_rows`` rows (PAX layout) keep every column
  column-major in one compressed stream: a key lookup decompresses ONE page.
  Column codecs:
  - integers: offset + smallest unsigned width, optionally delta coded, or as
    a residual against a registered derivation (``state_id`` from lattice
    indices: the original ids are KEPT, only their redundancy is removed);
  - reals: the exact IEEE-754 bits, byte-shuffled (lossless, -0.0 kept);
  - text: dictionary or length-prefixed UTF-8; blobs: length-prefixed;
  - anything else (SQLite dynamic typing): tagged JSON, floats as ``float.hex``.
  NULL is a separate bitmap. Decoded values equal the source exactly.
* Rows of a table can be split into a 'data' stream (frequent states, large
  blocks) and a 'detail' stream (e.g. violations / unresolved, small blocks):
  both are sorted by the primary key, so key lookups and ordered reads work
  across them.
* Coded columns name their codebook namespace; values unknown to the
  codebook are stored unchanged and listed in the block header.
"""
from __future__ import annotations

import base64
import bisect
import heapq
import io
import json
import lzma
import mmap
import operator
import os
import struct
import zlib
from collections import OrderedDict

import numpy as np

try:
    from . import codebook as cb
except ImportError:  # pragma: no cover
    import codebook as cb

MAGIC = b'FXCB\r\n\x1a\n'
FORMAT_VERSION = 1
BLOCK_MAGIC = b'FXBK'
TRAILER_MAGIC = b'FXCBEND!'
KINDS = ('schema', 'data', 'detail', 'footer')
PACKED_KEY = '__pk'          # hidden per-page column: mixed-radix packed primary key


class FormatError(ValueError):
    pass


# ---------------------------------------------------------------------------
# Derivations (redundant id columns stored as residuals)
# ---------------------------------------------------------------------------

def _state_id(cols, p):
    nt, nz = p['nt'], p['nz']
    return (cols[0] * nt + cols[1]) * nz + cols[2]


def _neighbour_id(cols, p):
    axis, ia, it, iz = cols
    na, nt, nz = p['na'], p['nt'], p['nz']
    ia2 = np.where(axis == p['axis_azimuth'], (ia + 1) % na, ia)
    it2 = np.where(axis == p['axis_tilt'], it + 1, it)
    iz2 = np.where(axis == p['axis_z'], iz + 1, iz)
    return (ia2 * nt + it2) * nz + iz2


DERIVATIONS = {'state_id': _state_id, 'neighbour_id': _neighbour_id}


# ---------------------------------------------------------------------------
# Column codecs
# ---------------------------------------------------------------------------

def _compress(raw, codec, level):
    if codec == 'zlib':
        return zlib.compress(raw, level)
    if codec == 'lzma':
        return lzma.compress(raw, preset=level)
    if codec == 'none':
        return raw
    raise FormatError(f'ismeretlen tömörítés: {codec}')


def _decompress(data, codec):
    if codec == 'zlib':
        return zlib.decompress(data)
    if codec == 'lzma':
        return lzma.decompress(data)
    if codec == 'none':
        return bytes(data)
    raise FormatError(f'ismeretlen tömörítés: {codec}')


def _uint_dtype(span):
    for dt in (np.uint8, np.uint16, np.uint32, np.uint64):
        if span <= np.iinfo(dt).max:
            return dt
    raise OverflowError(span)


def _pack_ints(arr):
    """int64 array → (bytes, params): offset + smallest unsigned width, plain or delta."""
    if len(arr) == 0:
        return b'', {'mode': 'plain', 'base': 0, 'dtype': 'uint8'}
    lo, hi = int(arr.min()), int(arr.max())
    if hi - lo >= 2 ** 62:                       # no safe offset/delta: raw int64
        return arr.astype('<i8').tobytes(), {'mode': 'raw64'}
    mode, span, base, values = 'plain', hi - lo, lo, arr
    if len(arr) > 1 and span > 255:
        d = np.diff(arr)                          # |d| ≤ hi − lo < 2^62: no overflow
        dlo, dhi = int(d.min()), int(d.max())
        if dhi - dlo < span:
            mode, span, base, values = 'delta', dhi - dlo, dlo, d
    dt = np.dtype(_uint_dtype(span)).newbyteorder('<')
    params = {'mode': mode, 'base': base, 'dtype': dt.name}
    if mode == 'delta':
        params['first'] = int(arr[0])
    return (values - base).astype(dt).tobytes(), params


def _unpack_ints(raw, n, params):
    if params['mode'] == 'raw64':
        return np.frombuffer(raw, dtype='<i8', count=n).astype(np.int64)
    if n == 0:
        return np.zeros(0, dtype=np.int64)
    dt = np.dtype(params['dtype']).newbyteorder('<')
    base = params['base']
    if params['mode'] == 'plain':
        v = np.frombuffer(raw, dtype=dt, count=n).astype(np.int64)
        return v + base
    d = np.frombuffer(raw, dtype=dt, count=n - 1).astype(np.int64) + base
    out = np.empty(n, dtype=np.int64)
    out[0] = params['first']
    np.cumsum(d, out=out[1:])
    out[1:] += params['first']
    return out


def _bitmap(mask):
    return np.packbits(np.asarray(mask, dtype=bool)).tobytes()


def _unbitmap(raw, n):
    return np.unpackbits(np.frombuffer(raw, dtype=np.uint8), count=n).astype(bool)


def _column_type(values):
    types = set(map(type, values))
    types.discard(type(None))
    if not types:
        return 'null'
    if types == {int}:
        return 'int'
    if types == {float}:
        return 'real'
    if types == {str}:
        return 'text'
    if types == {bytes}:
        return 'blob'
    return 'mixed'


def _encode_numeric(ctype, arr, mask, derived=None):
    """Same bytes / params as ``_encode_column`` for an int / real numpy slice."""
    n = len(arr)
    has_null = mask is not None and bool(mask.any())
    parts, params = [], {'type': ctype, 'null': has_null}
    if has_null:
        nb = np.packbits(mask).tobytes()
        parts.append(nb)
        params['null_len'] = len(nb)
    if ctype == 'int':
        if derived is not None:
            arr = arr - derived
            params['residual'] = True
        raw, p = _pack_ints(arr)
        parts.append(raw)
        params['ints'] = p
    else:
        bits = arr.view('<u8')
        if has_null:
            bits = bits[~mask]                       # NULL slots are not stored
            params['compact'] = True
        uniq, codes = np.unique(bits, return_inverse=True)
        if 0 < len(uniq) <= 255 and len(uniq) * 8 < len(bits) * 7:
            raw, p = _pack_ints(codes.astype(np.int64))
            params.update({'fdict': len(uniq), 'ints': p})
            parts += [uniq.astype('<u8').tobytes(), raw]
        else:
            m = len(bits)
            parts.append(np.ascontiguousarray(bits.view(np.uint8).reshape(m, 8).T).tobytes())
    return b''.join(parts), params


def _encode_column(values, derived=None):
    """→ (type, raw bytes, params, int64 array or None). ``derived``: expected int64
    array (residual coding of a redundant id column)."""
    n = len(values)
    ctype = _column_type(values)
    has_null = None in values
    parts, params = [], {'type': ctype, 'null': has_null}
    arr_out = None
    if has_null:
        nb = _bitmap([v is None for v in values])
        parts.append(nb)
        params['null_len'] = len(nb)
    if ctype == 'null':
        pass
    elif ctype == 'int':
        arr = np.array([0 if v is None else v for v in values] if has_null else values,
                       dtype=np.int64)
        arr_out = arr if not has_null else None
        if derived is not None:
            arr = arr - derived
            params['residual'] = True
        raw, p = _pack_ints(arr)
        parts.append(raw)
        params['ints'] = p
    elif ctype == 'real':
        arr = np.array([0.0 if v is None else v for v in values] if has_null else values,
                       dtype=np.float64)
        bits = arr.view('<u8')
        parts.append(np.ascontiguousarray(bits.view(np.uint8).reshape(n, 8).T).tobytes())
    elif ctype in ('text', 'blob'):
        enc = [b'' if v is None else (v.encode('utf-8') if ctype == 'text' else v)
               for v in values]
        uniq = list(dict.fromkeys(enc))
        if len(uniq) <= 65535 and len(uniq) * 2 <= n:
            index = {u: i for i, u in enumerate(uniq)}
            codes = np.fromiter((index[e] for e in enc), dtype=np.int64, count=n)
            raw, p = _pack_ints(codes)
            dict_lens = np.array([len(u) for u in uniq], dtype=np.int64)
            lraw, lp = _pack_ints(dict_lens)
            blob = b''.join(uniq)
            params.update({'str': 'dict', 'ints': p, 'dict_n': len(uniq), 'dict_lens': lp,
                           'dict_lens_len': len(lraw), 'dict_len': len(blob)})
            parts += [lraw, blob, raw]
        else:
            lens = np.array([len(e) for e in enc], dtype=np.int64)
            lraw, lp = _pack_ints(lens)
            params.update({'str': 'plain', 'ints': lp, 'lens_len': len(lraw)})
            parts += [lraw, b''.join(enc)]
    else:                                               # mixed SQLite storage classes
        def tag(v):
            if v is None:
                return None
            if isinstance(v, bool):
                raise FormatError('bool nem SQLite tárolási osztály')
            if isinstance(v, int):
                return ['i', str(v)]
            if isinstance(v, float):
                return ['f', v.hex()]
            if isinstance(v, str):
                return ['t', v]
            if isinstance(v, bytes):
                return ['b', base64.b64encode(v).decode()]
            raise FormatError(f'nem tárolható típus: {type(v)}')
        parts.append(json.dumps([tag(v) for v in values], separators=(',', ':')).encode())
    return ctype, b''.join(parts), params, arr_out


def _decode_column(raw, n, params, derived=None):
    """→ (values, null mask or None). values: numpy array (int/real) or list."""
    pos = 0
    mask = None
    if params['null']:
        mask = _unbitmap(raw[:params['null_len']], n)
        pos = params['null_len']
    ctype = params['type']
    body = raw[pos:]
    if ctype == 'null':
        return [None] * n, np.ones(n, dtype=bool)
    if ctype == 'int':
        v = _unpack_ints(body, n, params['ints'])
        if params.get('residual'):
            if derived is None:
                raise FormatError('a maradékkódolt oszlophoz a származtatás hiányzik')
            v = v + derived
        return v, mask
    if ctype == 'real':
        m = n if not params.get('compact') else int(n - mask.sum())
        if params.get('fdict'):
            k = params['fdict']
            uniq = np.frombuffer(body, dtype='<u8', count=k)
            codes = _unpack_ints(body[8 * k:], m, params['ints'])
            bits = uniq[codes]
        else:
            planes = np.frombuffer(body, dtype=np.uint8, count=8 * m).reshape(8, m)
            bits = np.ascontiguousarray(planes.T).view('<u8').reshape(m)
        if params.get('compact'):
            full = np.zeros(n, dtype='<u8')
            full[~mask] = bits
            bits = full
        return bits.view('<f8').astype(np.float64), mask
    if ctype in ('text', 'blob'):
        def conv(b):
            return b.decode('utf-8') if ctype == 'text' else b
        if params['str'] == 'dict':
            lraw = body[:params['dict_lens_len']]
            lens = _unpack_ints(lraw, params['dict_n'], params['dict_lens'])
            p = params['dict_lens_len']
            blob = body[p:p + params['dict_len']]
            p += params['dict_len']
            ends = np.cumsum(lens)
            starts = ends - lens
            uniq = [conv(bytes(blob[s:e])) for s, e in zip(starts.tolist(), ends.tolist())]
            codes = _unpack_ints(body[p:], n, params['ints'])
            vals = [uniq[c] for c in codes.tolist()]
        else:
            lens = _unpack_ints(body[:params['lens_len']], n, params['ints'])
            blob = body[params['lens_len']:]
            ends = np.cumsum(lens)
            starts = ends - lens
            vals = [conv(bytes(blob[s:e])) for s, e in zip(starts.tolist(), ends.tolist())]
        if mask is not None:
            vals = [None if m else v for v, m in zip(vals, mask.tolist())]
        return vals, mask
    if ctype == 'mixed':
        out = []
        for t in json.loads(bytes(body).decode()):
            if t is None:
                out.append(None)
            elif t[0] == 'i':
                out.append(int(t[1]))
            elif t[0] == 'f':
                out.append(float.fromhex(t[1]))
            elif t[0] == 't':
                out.append(t[1])
            else:
                out.append(base64.b64decode(t[1]))
        return out, mask
    raise FormatError(f'ismeretlen oszloptípus: {ctype}')


_CT = {'null': 0, 'int': 1, 'real': 2, 'text': 3, 'blob': 4, 'mixed': 5}
_CT_NAME = {v: k for k, v in _CT.items()}
_MODE = {'plain': 0, 'delta': 1, 'raw64': 2}
_MODE_NAME = {v: k for k, v in _MODE.items()}
_DT = ('uint8', 'uint16', 'uint32', 'uint64')
# ctype, null, residual, strmode, null_len, body_len, ints A, ints B, aux1..3
COLHDR = struct.Struct('<BBBBII' + 'BBqq' * 2 + 'III')
PAGE_DIR = np.dtype([('n', '<u4'), ('off', '<u8'), ('len', '<u4'), ('raw', '<u4'),
                     ('crc', '<u4')])


def _ip_pack(p):
    if not p:
        return (0, 0, 0, 0)
    if p['mode'] == 'raw64':
        return (_MODE['raw64'], 0, 0, 0)
    return (_MODE[p['mode']], _DT.index(p['dtype']), int(p['base']), int(p.get('first', 0)))


def _ip_unpack(mode, dt, base, first):
    name = _MODE_NAME[mode]
    if name == 'raw64':
        return {'mode': 'raw64'}
    out = {'mode': name, 'base': base, 'dtype': _DT[dt], 'size': 1 << dt}
    if name == 'delta':
        out['first'] = first
    return out


def _params_pack(params, body_len):
    t = params['type']
    strmode = (1 if params.get('str') == 'dict' else 0) | (2 if params.get('compact') else 0)
    ia = _ip_pack(params.get('ints'))
    ib = _ip_pack(params.get('dict_lens'))
    aux1 = params.get('dict_n', params.get('fdict', 0))
    aux2 = params.get('dict_lens_len', params.get('lens_len', 0))
    aux3 = params.get('dict_len', 0)
    return COLHDR.pack(_CT[t], int(params['null']), int(bool(params.get('residual'))), strmode,
                       params.get('null_len', 0), body_len, *ia, *ib, aux1, aux2, aux3)


def _params_unpack(fields):
    (ct, null, resid, strmode, null_len, body_len, am, ad, ab, af, bm, bd, bb, bf,
     aux1, aux2, aux3) = fields
    t = _CT_NAME[ct]
    p = {'type': t, 'null': bool(null)}
    if null:
        p['null_len'] = null_len
    if resid:
        p['residual'] = True
    if t == 'int':
        p['ints'] = _ip_unpack(am, ad, ab, af)
    elif t == 'real':
        if strmode & 2:
            p['compact'] = True
        if aux1:
            p['fdict'] = aux1
            p['ints'] = _ip_unpack(am, ad, ab, af)
    elif t in ('text', 'blob'):
        p['ints'] = _ip_unpack(am, ad, ab, af)
        if strmode & 1:
            p.update({'str': 'dict', 'dict_n': aux1, 'dict_lens': _ip_unpack(bm, bd, bb, bf),
                      'dict_lens_len': aux2, 'dict_len': aux3})
        else:
            p.update({'str': 'plain', 'lens_len': aux2})
    return p, body_len


def _value_at(body, n, params, j, derived_j=0):
    """One value of an encoded column without decoding the whole column."""
    if params['null']:
        if body[j >> 3] & (0x80 >> (j & 7)):
            return None
        pos = params['null_len']
    else:
        pos = 0
    t = params['type']
    if t == 'int':
        ip = params['ints']
        if ip['mode'] == 'raw64':
            v = int.from_bytes(body[pos + 8 * j:pos + 8 * j + 8], 'little', signed=True)
        elif ip['mode'] == 'plain':
            size = ip.get('size') or np.dtype(ip['dtype']).itemsize
            v = int.from_bytes(body[pos + size * j:pos + size * j + size], 'little') + ip['base']
        else:
            if j == 0:
                v = ip['first']
            else:
                d = np.frombuffer(body, dtype=np.dtype(ip['dtype']).newbyteorder('<'),
                                  count=j, offset=pos)
                v = ip['first'] + int(d.sum(dtype=np.int64)) + ip['base'] * j
        return v + derived_j if params.get('residual') else v
    if t == 'real':
        m, jj = n, j
        if params.get('compact'):
            bits_before = np.unpackbits(np.frombuffer(body, dtype=np.uint8,
                                                      count=params['null_len']), count=n)
            m = n - int(bits_before.sum())
            jj = j - int(bits_before[:j].sum())
        if params.get('fdict'):
            k = params['fdict']
            ip = params['ints']
            code = _value_at(body[pos + 8 * k:], m, {'type': 'int', 'null': False, 'ints': ip}, jj)
            return struct.unpack_from('<d', body, pos + 8 * code)[0]
        return struct.unpack('<d', bytes(body[pos + k * m + jj] for k in range(8)))[0]
    raise KeyError(t)                                    # caller falls back to full decode


def to_python(values, mask):
    """Column → list of exact Python values (None for NULL)."""
    if isinstance(values, np.ndarray):
        vals = values.tolist()
    else:
        vals = list(values)
    if mask is not None:
        vals = [None if m else v for v, m in zip(vals, mask.tolist())]
    return vals


# ---------------------------------------------------------------------------
# Low-level block I/O
# ---------------------------------------------------------------------------

def _crc(data):
    return zlib.crc32(data) & 0xFFFFFFFF


def _block_bytes(header, payload):
    h = json.dumps(header, separators=(',', ':'), sort_keys=True).encode()
    return BLOCK_MAGIC + struct.pack('<II', len(h), _crc(h)) + h + payload


def _key_json(key):
    return [k if not isinstance(k, bytes) else base64.b64encode(k).decode() for k in key]


class BlockWriter:
    """Streaming writer; ``close()`` writes the footer and the trailer (the commit).

    A block holds ``block_rows`` rows of one table and kind; inside it, pages of
    ``page_rows`` rows keep every column column-major in ONE compressed stream
    (PAX layout): a key lookup decompresses one page, a bulk read every page once.
    """

    def __init__(self, path, meta=None, codebook=None, codec='zlib', level=6,
                 block_rows=16384, detail_block_rows=1024, page_rows=512):
        self.path = str(path)
        self.codebook = codebook or cb.DEFAULT
        self.codec, self.level = codec, level
        self.block_rows, self.detail_block_rows = block_rows, detail_block_rows
        self.page_rows = page_rows
        self.f = open(self.path, 'wb')
        header = {'format': FORMAT_VERSION, 'meta': meta or {},
                  'codebook': self.codebook.to_json(),
                  'codebook_sha256': self.codebook.sha256(),
                  'codec': codec, 'level': level, 'page_rows': page_rows}
        h = json.dumps(header, sort_keys=True).encode()
        self.f.write(MAGIC + struct.pack('<II', FORMAT_VERSION, len(h)) + h +
                     struct.pack('<I', _crc(h)))
        self.tables = {}
        self.buffers = {}
        self.index = []
        self.seq = 0
        self.closed = False

    def add_table(self, name, columns, pk, sql=None, decltypes=None, rowid=False,
                  codes=None, partition=None, derive=None, meta=None):
        """``partition``: {'column': c, 'common': [values]} → other rows go to 'detail'.
        ``derive``: {column: [function, [arg columns], {params}]}."""
        for c in (codes or {}):
            if c not in columns:
                raise FormatError(f'{name}: ismeretlen kódolt oszlop {c}')
        for c, ns in (codes or {}).items():
            if ns not in self.codebook.ns:
                raise FormatError(f'{name}.{c}: ismeretlen névtér {ns}')
        info = {'table': name, 'columns': list(columns), 'pk': list(pk), 'sql': sql,
                'decltypes': decltypes, 'rowid': rowid, 'codes': codes or {},
                'partition': partition, 'derive': derive or {}, 'meta': meta or {}}
        self.tables[name] = info
        self.buffers[name] = {'data': [], 'detail': []}
        self._write_block({'kind': 'schema', 'table': name, 'rows': 0, 'info': info}, b'')
        return info

    def append(self, name, rows):
        info = self.tables[name]
        part = info['partition']
        bufs = self.buffers[name]
        if part:
            k = info['columns'].index(part['column'])
            common = set(part['common'])
            for r in rows:
                (bufs['data'] if r[k] in common else bufs['detail']).append(r)
        else:
            bufs['data'].extend(rows)
        for kind, limit in (('data', self.block_rows), ('detail', self.detail_block_rows)):
            while len(bufs[kind]) >= limit:
                chunk, bufs[kind] = bufs[kind][:limit], bufs[kind][limit:]
                self._write_rows(name, kind, chunk)

    def _write_rows(self, name, kind, rows):
        info = self.tables[name]
        cols = info['columns']
        n = len(rows)
        columns = list(zip(*rows))
        pk_idx = [cols.index(c) for c in info['pk']]
        header = {'kind': kind, 'table': name, 'rows': n, 'codec': self.codec,
                  'key_first': _key_json([rows[0][i] for i in pk_idx]),
                  'key_last': _key_json([rows[-1][i] for i in pk_idx]),
                  'zone': {}, 'unknown_codes': {}}
        # block-level typing / numpy conversion (zone maps, unknown codes, page slices)
        numeric = {}                         # column → (ctype, values array, null mask)
        for ci, c in enumerate(cols):
            values = columns[ci]
            ctype = _column_type(values)
            if ctype not in ('int', 'real'):
                continue
            has_null = None in values
            if has_null:
                mask = np.fromiter((v is None for v in values), dtype=bool, count=n)
                fill = 0 if ctype == 'int' else 0.0
                arr = np.array([fill if v is None else v for v in values],
                               dtype=np.int64 if ctype == 'int' else np.float64)
            else:
                mask = None
                arr = np.array(values, dtype=np.int64 if ctype == 'int' else np.float64)
            numeric[c] = (ctype, arr, mask)
            if ctype == 'int':
                live = arr if mask is None else arr[~mask]
                header['zone'][c] = [int(live.min()), int(live.max())]
                if c in info['codes']:
                    ns = info['codes'][c]
                    bad = [int(v) for v in np.unique(live)
                           if not self.codebook.is_known(ns, int(v))]
                    if bad:
                        header['unknown_codes'][c] = bad[:100]
        pk_cols = info['pk']
        if all(c in numeric and numeric[c][0] == 'int' and numeric[c][2] is None
               for c in pk_cols):
            mins = [header['zone'][c][0] for c in pk_cols]
            widths = [max(1, (header['zone'][c][1] - m).bit_length())
                      for c, m in zip(pk_cols, mins)]
            if sum(widths) <= 62:
                packed = np.zeros(n, dtype=np.int64)
                for c, m, w in zip(pk_cols, mins, widths):
                    packed = (packed << w) | (numeric[c][1] - m)
                numeric[PACKED_KEY] = ('int', packed, None)
                header['pk_pack'] = {'mins': mins, 'widths': widths}
        derived_full = {}
        for c, (fn, args, p) in info['derive'].items():
            if c in numeric and numeric[c][0] == 'int' and all(
                    a in numeric and numeric[a][0] == 'int' and numeric[a][2] is None
                    for a in args):
                derived_full[c] = DERIVATIONS[fn]([numeric[a][1] for a in args], p)
        order = [c for c in cols if c not in info['derive']] + \
            [c for c in cols if c in info['derive']] + \
            ([PACKED_KEY] if PACKED_KEY in numeric else [])
        pdir, firsts, body = [], [], io.BytesIO()
        for p0 in range(0, n, self.page_rows):
            p1 = min(n, p0 + self.page_rows)
            hdrs, bodies = [], []
            for c in order:
                if c in numeric:
                    ctype, arr, mask = numeric[c]          # incl. the packed key column
                    der = derived_full.get(c)
                    raw, params = _encode_numeric(
                        ctype, arr[p0:p1], None if mask is None else mask[p0:p1],
                        None if der is None else der[p0:p1])
                else:
                    _, raw, params, _ = _encode_column(columns[cols.index(c)][p0:p1])
                hdrs.append(_params_pack(params, len(raw)))
                bodies.append(raw)
            rawpage = b''.join(hdrs) + b''.join(bodies)
            stored = _compress(rawpage, self.codec, self.level)
            pdir.append((p1 - p0, body.tell(), len(stored), len(rawpage), _crc(stored)))
            firsts.append(_key_json([rows[p0][i] for i in pk_idx]))
            body.write(stored)
        dir_pages = np.array(pdir, dtype=PAGE_DIR).tobytes()
        directory = dir_pages + zlib.compress(json.dumps(firsts, separators=(',', ':'))
                                              .encode(), 6)
        header['dir_len'] = len(directory)
        header['dir_pages_len'] = len(dir_pages)
        header['dir_crc'] = _crc(directory)
        header['pages'] = len(pdir)
        header['columns'] = order
        data = directory + body.getvalue()
        header['payload_len'] = len(data)
        self._write_block(header, data)

    def _write_block(self, header, payload):
        header = {**header, 'seq': self.seq}
        self.seq += 1
        offset = self.f.tell()
        self.f.write(_block_bytes(header, payload))
        self.index.append([offset, header])

    def flush_table(self, name):
        for kind in ('data', 'detail'):
            if self.buffers[name][kind]:
                self._write_rows(name, kind, self.buffers[name][kind])
                self.buffers[name][kind] = []

    def close(self):
        if self.closed:
            return
        for name in self.tables:
            self.flush_table(name)
        footer = zlib.compress(json.dumps(self.index, separators=(',', ':')).encode(), 6)
        offset = self.f.tell()
        self.f.write(_block_bytes({'kind': 'footer', 'table': None, 'rows': len(self.index),
                                   'seq': self.seq, 'payload_len': len(footer),
                                   'crc': _crc(footer)}, footer))
        off = struct.pack('<Q', offset)
        self.f.write(TRAILER_MAGIC + off + struct.pack('<I', _crc(off)))
        self.f.flush()
        os.fsync(self.f.fileno())
        self.f.close()
        self.closed = True

    def abort(self):
        """Close the file WITHOUT the commit (simulates an interrupted save)."""
        self.f.flush()
        self.f.close()
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_):
        if exc_type is None:
            self.close()
        else:
            self.abort()


class _Entry:
    __slots__ = ('offset', 'header', 'start', 'first', 'last')

    def __init__(self, offset, header, start):
        self.offset, self.header, self.start = offset, header, start
        self.first = tuple(header.get('key_first') or ())
        self.last = tuple(header.get('key_last') or ())


class BlockReader:
    """Reader; recovers the intact blocks of an interrupted or damaged file."""

    def __init__(self, path, cache_items=256):
        self.path = str(path)
        self._file = None
        try:
            self._open(cache_items)
        except Exception:
            if self._file is not None:
                self._file.close()
            raise

    def _open(self, cache_items):
        self._file = open(self.path, 'rb')
        size = os.fstat(self._file.fileno()).st_size
        self.buf = mmap.mmap(self._file.fileno(), 0, access=mmap.ACCESS_READ) if size else b''
        b = self.buf
        if len(b) < 20:
            raise FormatError('túl rövid FXCB fájl')
        if b[:8] != MAGIC:
            raise FormatError('nem FXCB fájl')
        fmt, hlen = struct.unpack_from('<II', b, 8)
        if fmt > FORMAT_VERSION:
            raise FormatError(f'újabb formátum ({fmt}); ez az olvasó {FORMAT_VERSION}')
        h = b[16:16 + hlen]
        (hcrc,) = struct.unpack_from('<I', b, 16 + hlen)
        if _crc(h) != hcrc:
            raise FormatError('sérült fájlfejléc')
        self.header = json.loads(h)
        self.codebook = cb.Codebook.from_json(self.header['codebook'])
        self.body_start = 20 + hlen
        self.status = {'committed': False, 'recovered': False, 'damaged_blocks': [],
                       'lost_tail_bytes': 0, 'unknown_block_kinds': []}
        entries = self._from_footer()
        if entries is None:
            entries = self._scan()
            self.status['recovered'] = True
        else:
            self.status['committed'] = True
        self.tables, self.blocks = {}, {}
        for e in entries:
            kind = e.header['kind']
            if kind == 'schema':
                self.tables[e.header['table']] = e.header['info']
            elif kind in ('data', 'detail'):
                self.blocks.setdefault((e.header['table'], kind), []).append(e)
            else:
                self.status['unknown_block_kinds'].append(kind)
        for lst in self.blocks.values():
            lst.sort(key=lambda e: e.header['seq'])
        self._firsts = {k: [e.first for e in v] for k, v in self.blocks.items()}
        self.cache = OrderedDict()
        self.cache_size = cache_items
        self._dirs, self._pfirsts = {}, {}

    # -- opening --------------------------------------------------------------
    def _read_block_at(self, pos):
        b = self.buf
        if pos + 12 > len(b) or b[pos:pos + 4] != BLOCK_MAGIC:
            return None
        hlen, hcrc = struct.unpack_from('<II', b, pos + 4)
        h = b[pos + 12:pos + 12 + hlen]
        if len(h) != hlen or _crc(h) != hcrc:
            return None
        header = json.loads(h)
        start = pos + 12 + hlen
        if start + header.get('payload_len', 0) > len(b):
            return None
        return header, start

    def _from_footer(self):
        b = self.buf
        if b[-20:-12] != TRAILER_MAGIC:
            return None
        off = b[-12:-4]
        (crc,) = struct.unpack_from('<I', b, len(b) - 4)
        if _crc(off) != crc:
            return None
        (offset,) = struct.unpack('<Q', off)
        got = self._read_block_at(offset)
        if got is None or got[0]['kind'] != 'footer':
            return None
        header, start = got
        payload = b[start:start + header['payload_len']]
        if _crc(payload) != header['crc']:
            return None
        out = []
        for off_i, hdr in json.loads(zlib.decompress(payload)):
            got = self._read_block_at(off_i)
            if got is None:
                self.status['damaged_blocks'].append({'offset': off_i, 'reason': 'fejléc'})
                continue
            out.append(_Entry(off_i, hdr, got[1]))
        return out

    def _parse_dir(self, header, start):
        d = os.pread(self._file.fileno(), header['dir_len'], start)
        if _crc(d) != header['dir_crc']:
            return None
        k = header['dir_pages_len']
        pages = np.frombuffer(d[:k], dtype=PAGE_DIR)
        firsts = [tuple(f) for f in json.loads(zlib.decompress(d[k:]))]
        return {'pages': pages, 'firsts': firsts, 'base': start + header['dir_len']}

    def _block_intact(self, header, start):
        dirs = self._parse_dir(header, start)
        if dirs is None:
            return False
        b, base = self.buf, dirs['base']
        for off, ln, crc in zip(dirs['pages']['off'].tolist(), dirs['pages']['len'].tolist(),
                                dirs['pages']['crc'].tolist()):
            if _crc(b[base + off:base + off + ln]) != crc:
                return False
        return True

    def _scan(self):
        b, pos, out = self.buf, self.body_start, []
        end_ok = pos
        while pos < len(b):
            got = self._read_block_at(pos)
            if got is None:
                nxt = b.find(BLOCK_MAGIC, pos + 1)
                if nxt < 0:
                    break
                self.status['damaged_blocks'].append({'offset': pos, 'reason': 'átugrott bájtok',
                                                      'bytes': nxt - pos})
                pos = nxt
                continue
            header, start = got
            end = start + header.get('payload_len', 0)
            if header['kind'] in ('data', 'detail') and not self._block_intact(header, start):
                self.status['damaged_blocks'].append({'offset': pos, 'reason': 'CRC',
                                                      'seq': header['seq']})
                pos = end
                continue
            if header['kind'] != 'footer':
                out.append(_Entry(pos, header, start))
            pos = end_ok = end
        self.status['lost_tail_bytes'] = len(b) - end_ok
        return out

    # -- cache / pages ------------------------------------------------------------------
    def _cached(self, key, factory):
        hit = self.cache.get(key)
        if hit is not None:
            self.cache.move_to_end(key)
            return hit
        value = factory()
        self.cache[key] = value
        if len(self.cache) > self.cache_size:
            self.cache.popitem(last=False)
        return value

    def directory(self, entry):
        """{'pages': PAGE_DIR array, 'firsts': [first key per page], 'base': offset}."""
        seq = entry.header['seq']
        hit = self._dirs.get(seq)
        if hit is None:
            hit = self._parse_dir(entry.header, entry.start)
            if hit is None:
                raise FormatError(f'CRC-hiba: blokk {seq} lapkönyvtár')
            self._dirs[seq] = hit                     # small; kept for the reader's life
        return hit

    def _read(self, off, ln):
        return os.pread(self._file.fileno(), ln, off)

    def page_span(self, entry, pi):
        """(absolute offset, stored length) of page ``pi`` of a block."""
        d = self.directory(entry)
        return d['base'] + int(d['pages']['off'][pi]), int(d['pages']['len'][pi])

    def _load_page(self, entry, pi):
        """(raw bytes, rows, {column: (offset, length, params)}) of one page."""
        off, ln = self.page_span(entry, pi)
        stored = self._read(off, ln)
        if _crc(stored) != int(self.directory(entry)['pages']['crc'][pi]):
            raise FormatError(f'CRC-hiba: blokk {entry.header["seq"]}, lap {pi}')
        raw = _decompress(stored, entry.header['codec'])
        names = entry.header['columns']
        pos = COLHDR.size * len(names)
        layout = {}
        for name, fields in zip(names, COLHDR.iter_unpack(raw[:pos])):
            params, ln_c = _params_unpack(fields)
            layout[name] = (pos, ln_c, params)
            pos += ln_c
        return raw, int(self.directory(entry)['pages']['n'][pi]), layout

    def _page(self, entry, pi):
        return self._cached(('page', entry.header['seq'], pi), lambda: self._load_page(entry, pi))

    def _decode_page(self, entry, pi, names, page=None, out=None):
        """{name: (values, mask)} of one page (residual columns get their arguments)."""
        info = self.tables[entry.header['table']]
        raw, n, layout = self._page(entry, pi) if page is None else page
        out = {} if out is None else out
        for name in names:
            if name in out:
                continue
            off, ln, params = layout[name]
            derived = None
            if params.get('residual'):
                fn, args, p = info['derive'][name]
                self._decode_page(entry, pi, args, (raw, n, layout), out)
                derived = DERIVATIONS[fn]([out[a][0] for a in args], p)
            out[name] = _decode_column(raw[off:off + ln], n, params, derived)
        return out

    def _page_column(self, entry, pi, name):
        return self._cached(('col', entry.header['seq'], pi, name),
                            lambda: self._decode_page(entry, pi, [name])[name])

    def _value(self, entry, pi, name, j):
        """One value at row j of a page (fast path for integers and reals)."""
        info = self.tables[entry.header['table']]
        raw, n, layout = self._page(entry, pi)
        off, ln, params = layout[name]
        try:
            derived_j = 0
            if params.get('residual'):
                fn, args, p = info['derive'][name]
                vals = [np.array([self._value(entry, pi, a, j)], dtype=np.int64) for a in args]
                derived_j = int(DERIVATIONS[fn](vals, p)[0])
            return _value_at(raw[off:off + ln], n, params, j, derived_j)
        except KeyError:
            v, m = self._page_column(entry, pi, name)
            return None if m is not None and m[j] else \
                (v[j].item() if isinstance(v, np.ndarray) else v[j])

    # -- bulk access ----------------------------------------------------------------------
    def entries(self, table, kinds=('data', 'detail')):
        out = []
        for k in kinds:
            out += self.blocks.get((table, k), [])
        return out

    def row_count(self, table, kinds=('data', 'detail')):
        return sum(e.header['rows'] for e in self.entries(table, kinds))

    def _block_columns(self, entry, names):
        """Decode every page of a block once → {name: (values, mask)} for the block."""
        parts = {n: [] for n in names}
        for pi in range(len(self.directory(entry)['pages'])):
            dec = self._decode_page(entry, pi, names, self._load_page(entry, pi))
            for n in names:
                parts[n].append(dec[n])
        return {n: _concat(parts[n]) for n in names}

    def read_columns(self, table, columns=None, kinds=('data', 'detail'), entries=None):
        """Concatenated columns (numpy for numeric, list otherwise) + null masks."""
        info = self.tables[table]
        columns = list(columns or info['columns'])
        entries = self.entries(table, kinds) if entries is None else entries
        total = sum(e.header['rows'] for e in entries)
        out = {c: None for c in columns}
        pos = 0
        for e in entries:
            block = self._block_columns(e, columns)
            n = e.header['rows']
            for c in columns:
                v, m = block[c]
                cur = out[c]
                if cur is None:
                    if isinstance(v, np.ndarray):
                        cur = [np.empty(total, dtype=v.dtype), None]
                    else:
                        cur = [[], None]
                    out[c] = cur
                if isinstance(cur[0], np.ndarray) and isinstance(v, np.ndarray) \
                        and v.dtype == cur[0].dtype:
                    cur[0][pos:pos + n] = v
                else:                                    # mixed types across blocks
                    if isinstance(cur[0], np.ndarray):
                        cur[0] = cur[0][:pos].tolist()
                    cur[0].extend(v.tolist() if isinstance(v, np.ndarray) else v)
                if m is not None:
                    if cur[1] is None:
                        cur[1] = np.zeros(total, dtype=bool)
                    cur[1][pos:pos + n] = m
            pos += n
        return {c: (tuple(v) if v is not None else ([], None)) for c, v in out.items()}

    def block_rows(self, entry, columns=None):
        info = self.tables[entry.header['table']]
        cols = list(columns or info['columns'])
        block = self._block_columns(entry, cols)
        return list(zip(*[to_python(*block[c]) for c in cols]))

    def rows(self, table, columns=None):
        """Every row in primary-key order (data and detail streams merged)."""
        info = self.tables[table]
        cols = columns or info['columns']
        pk = [cols.index(c) for c in info['pk']] if all(c in cols for c in info['pk']) else None
        streams = []
        for kind in ('data', 'detail'):
            ents = self.blocks.get((table, kind), [])
            if ents:
                streams.append((r for e in ents for r in self.block_rows(e, cols)))
        if pk is None or len(streams) < 2:
            for s in streams:
                yield from s
            return
        yield from heapq.merge(*streams, key=operator.itemgetter(*pk) if len(pk) > 1
                               else (lambda r, k=pk[0]: (r[k],)))

    # -- key lookup ---------------------------------------------------------------------
    def _page_keys(self, entry, pi):
        """Primary-key columns of a page (one decode, cached)."""
        def build():
            pk = self.tables[entry.header['table']]['pk']
            dec = self._decode_page(entry, pi, pk)
            arrs = [dec[c] for c in pk]
            if all(isinstance(a[0], np.ndarray) and a[1] is None for a in arrs):
                return ('arrays', [a[0] for a in arrs])
            return ('tuples', list(zip(*[to_python(*a) for a in arrs])))
        return self._cached(('keys', entry.header['seq'], pi), build)

    def find(self, table, key):
        """(entry, page, row index in page) of a primary key, or None."""
        key = tuple(key)
        for kind in ('data', 'detail'):
            firsts = self._firsts.get((table, kind))
            if not firsts:
                continue
            i = bisect.bisect_right(firsts, key) - 1
            if i < 0:
                continue
            e = self.blocks[(table, kind)][i]
            if key > e.last:
                continue
            pi = bisect.bisect_right(self.directory(e)['firsts'], key) - 1
            if pi < 0:
                continue
            pack = e.header.get('pk_pack')
            if pack is not None:
                v = 0
                for k, m, w in zip(key, pack['mins'], pack['widths']):
                    if not isinstance(k, int) or k - m < 0 or k - m >= (1 << w):
                        v = None
                        break
                    v = (v << w) | (k - m)
                if v is None:
                    continue
                packed = self._cached(('pk', e.header['seq'], pi),
                                      lambda: self._decode_page(e, pi, [PACKED_KEY])[PACKED_KEY][0])
                j = int(np.searchsorted(packed, v))
                if j < len(packed) and packed[j] == v:
                    return e, pi, j
                continue
            kind_k, keys = self._page_keys(e, pi)
            if kind_k == 'arrays':
                if not all(isinstance(k, int) for k in key):
                    continue
                hit = keys[0] == key[0]
                for arr, k in zip(keys[1:], key[1:]):
                    hit &= arr == k
                idx = np.flatnonzero(hit)
                if len(idx):
                    return e, pi, int(idx[0])
            else:
                j = bisect.bisect_left(keys, key)
                if j < len(keys) and keys[j] == key:
                    return e, pi, j
        return None

    def lookup(self, table, key, columns=None):
        hit = self.find(table, key)
        if hit is None:
            return None
        e, pi, j = hit
        info = self.tables[table]
        cols = columns or info['columns']
        raw, n, layout = self._page(e, pi)
        got = {}
        for c in [c for c in cols if c not in info['derive']] + \
                [c for c in cols if c in info['derive']]:
            off, ln, params = layout[c]
            try:
                derived_j = 0
                if params.get('residual'):
                    fn, args, p = info['derive'][c]
                    vals = [got[a] if a in got else self._value(e, pi, a, j) for a in args]
                    derived_j = int(DERIVATIONS[fn]([np.array([v], dtype=np.int64)
                                                     for v in vals], p)[0])
                got[c] = _value_at(raw[off:off + ln], n, params, j, derived_j)
            except KeyError:
                got[c] = self._value(e, pi, c, j)
        return tuple(got[c] for c in cols)

    # -- filtered reads (zone maps) -------------------------------------------------------
    def select(self, table, column, values, columns=None, kinds=('data', 'detail')):
        """Rows whose ``column`` is in ``values``; blocks skipped by their min/max zone."""
        values = sorted(set(int(v) for v in values))
        cols = columns or self.tables[table]['columns']
        out = []
        for e in self.entries(table, kinds):
            z = e.header['zone'].get(column)
            if z is not None and not any(z[0] <= v <= z[1] for v in values):
                continue
            for pi in range(len(self.directory(e)['pages'])):
                arr, mask = self._decode_page(e, pi, [column])[column]
                hit = np.isin(arr, values)
                if mask is not None:
                    hit &= ~mask
                idx = np.nonzero(hit)[0]
                if len(idx) == 0:
                    continue
                dec = self._decode_page(e, pi, cols)
                data = [dec[c] for c in cols]
                for j in idx.tolist():
                    out.append(tuple(None if m is not None and m[j] else
                                     (v[j].item() if isinstance(v, np.ndarray) else v[j])
                                     for v, m in data))
        return out

    def unknown_codes(self):
        out = {}
        for (table, _), ents in self.blocks.items():
            for e in ents:
                for c, vals in e.header.get('unknown_codes', {}).items():
                    out.setdefault(f'{table}.{c}', set()).update(vals)
        return {k: sorted(v) for k, v in out.items()}

    def close(self):
        self.cache.clear()
        self._dirs.clear()
        if isinstance(self.buf, mmap.mmap):
            self.buf.close()
        self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def verify(self):
        """Check every page / directory CRC; returns the list of failures."""
        bad = []
        for ents in self.blocks.values():
            for e in ents:
                if not self._block_intact(e.header, e.start):
                    bad.append(e.header['seq'])
        return bad


def _concat(parts):
    vals = [p[0] for p in parts]
    if vals and all(isinstance(v, np.ndarray) for v in vals) and \
            len({v.dtype for v in vals}) == 1:
        v = np.concatenate(vals)
    else:
        v = [x for p in vals for x in (p.tolist() if isinstance(p, np.ndarray) else p)]
    masks = [p[1] for p in parts]
    if any(m is not None for m in masks):
        m = np.concatenate([m if m is not None else np.zeros(len(p[0]), bool)
                            for m, p in zip(masks, parts)])
    else:
        m = None
    return v, m
