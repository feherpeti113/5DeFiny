"""GEOMETRY-INTEGRATION-01: selectable geometry modes, one section validity contract for the
planar, reference-plane and nonplanar slicers, the persistent knowledge store (schema 2) and
the headless / batch plumbing.

Small synthetic meshes only (no root STL). No ``numpy.testing`` (it spawns ``lscpu`` on
import, numpy gh-22982).
"""

import contextlib
import importlib.util
import io
import json
import math
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import trimesh

from core import slicer
from core.slicing import geometry_integration as gi
from core.slicing import geometry_knowledge as gk
from core.slicing import geometry_normalization as gn
from core.slicing import geometry_preprocess as gp
from core.slicing import nonplanar_layers as npl
from core.slicing import reference_layer_sequence as rls
from core.slicing import reference_plane_slicing as rps
from core.slicing.test_geometry_robustness import as_mesh, box, flap_box

REPO = Path(__file__).resolve().parents[5]


def overlap():
    """Two closed boxes overlapping in [5, 10]^2 x [0, 10] (no union): w = 2 there."""
    va, fa = box()
    vb, fb = box((5.0, 5.0, 0.0), (15.0, 15.0, 10.0))
    return as_mesh(np.vstack([va, vb]), np.vstack([fa, fb + len(va)]))


def inverted():
    """A closed box with every face reversed (an inverted shell)."""
    v, f = box()
    return as_mesh(v, f[:, ::-1])


def single():
    return as_mesh(*box())


def ramp():
    """Profile field with one slope (surface normal not vertical) for the nonplanar audit."""
    return npl.ProfileField((1.0, 0.0), (-5.0, 15.0), (0.0, 4.0))


def verdicts(mesh, mode, *, z=5.0, direction=1, tilt=0.0, profile=None, offset=None):
    """(planar, reference plane, nonplanar) unified records of one level."""
    prep = gi.prepare(mesh, mode)
    md = prep.mesh_data()
    tau = gn.contour_tolerance(np.asarray(prep.mesh.bounds))
    triangles = np.asarray(prep.mesh.vertices, dtype=float)[np.asarray(prep.mesh.faces)]
    try:
        slicer._slice_contours(triangles, z, tau, preserve_order=False,
                               **{k: v for k, v in prep.planar_kwargs().items()})
        planar = gi.planar_validity(mode)
    except Exception as exc:                         # ContourTopologyError
        planar = gi.planar_validity(mode, error=exc)
    result = rps.slice_at(md, direction, tilt, z)
    reference = gi.reference_plane_validity(mode, md, result)
    profile = profile or npl.ProfileField.flat()
    sequence = npl.build_sequence(md, profile, offsets=[z if offset is None else offset])
    nonplanar = gi.nonplanar_layer_validity(mode, sequence.layers[0], md, profile)
    return planar, reference, nonplanar


def brief(record):
    return record['verdict'], record['reason']


# ============================================================================= modes
class GeometryModeTests(unittest.TestCase):
    def test_modes_labels_and_rules(self):
        self.assertEqual(gi.MODES, ('legacy', 'normalized', 'robust'))
        self.assertEqual(gi.DEFAULT_MODE, 'legacy')
        self.assertEqual(set(gi.MODE_LABELS), set(gi.MODES))
        self.assertEqual(gi.MODE_RULES['legacy'], ())
        self.assertEqual(gi.MODE_RULES['normalized'], tuple(gn.RULE_IDS))
        self.assertEqual(gi.MODE_RULES['robust'], tuple(gn.RULE_IDS) + tuple(gp.RULE_IDS))
        with self.assertRaises(ValueError):
            gi.prepare(single(), 'bogus')
        with self.assertRaises(ValueError):
            gi.prepare(single(), 'legacy', policy=gn.NormalizationPolicy())

    def test_legacy_is_the_untouched_object_and_slices_bitwise(self):
        mesh = single()
        prep = gi.prepare(mesh, 'legacy')
        self.assertIs(prep.mesh, mesh)
        self.assertEqual(prep.decision, 'NOT_APPLIED')
        self.assertEqual(prep.planar_kwargs(), {})
        self.assertIsNone(prep.section_normalizer())
        self.assertIsNone(prep.reference_plane_validator())
        a = slicer.generate_planar_segments(mesh, layer_height=1.0)
        b = slicer.generate_planar_segments(prep.mesh, layer_height=1.0, **prep.planar_kwargs())
        self.assertEqual([[(p.x, p.y, p.z, p.e) for p in s.points] for s in a],
                         [[(p.x, p.y, p.z, p.e) for p in s.points] for s in b])
        ident = prep.identity()
        self.assertIsNone(ident['policy_sha256'])
        self.assertEqual(ident['original_geometry_sha256'], ident['prepared_geometry_sha256'])

    def test_validated_modes_equal_their_repair_paths(self):
        mesh = as_mesh(*flap_box(0.01))
        normalized, record = gn.normalize_mesh(mesh, gn.NormalizationPolicy())
        prep = gi.prepare(mesh, 'normalized')
        self.assertEqual(prep.record['mesh_normalization'], record)
        self.assertEqual(np.asarray(prep.mesh.faces).tobytes(),
                         np.asarray(normalized.faces).tobytes())
        self.assertEqual(prep.decision, 'CHANGED')
        self.assertIsInstance(prep.section_normalizer(), gn.SectionNormalizer)
        robust = gp.prepare_geometry(mesh)
        prep = gi.prepare(mesh, 'robust')
        self.assertEqual(prep.record['preprocess'], robust.record)
        self.assertEqual(prep.decision, 'ACCEPTED')
        self.assertEqual(np.asarray(prep.mesh.faces).tobytes(),
                         np.asarray(robust.mesh.faces).tobytes())
        self.assertIsInstance(prep.section_normalizer(), gp.RobustSectionNormalizer)
        self.assertIsNot(prep.section_normalizer(), prep.section_normalizer())
        self.assertGreater(prep.record['max_mesh_deviation_mm'], 0.0)
        self.assertIn('javítva', prep.summary_text())

    def test_invalid_input_fails_closed_only_in_validated_modes(self):
        v, f = box()
        v = v.copy()
        v[3, 0] = math.nan
        mesh = as_mesh(v, f)
        self.assertIs(gi.prepare(mesh, 'legacy').mesh, mesh)
        with self.assertRaises(ValueError):
            gi.prepare(mesh, 'normalized')
        with self.assertRaises(gp.GeometryPreprocessError):
            gi.prepare(mesh, 'robust')


# ============================================================================= validity
class SectionValidityTests(unittest.TestCase):
    def test_one_verdict_for_all_three_slicers(self):
        cases = {
            ('single', 'legacy'): [('VALID', None)] * 3,
            ('single', 'normalized'): [('VALID', None)] * 3,
            ('single', 'robust'): [('VALID', None)] * 3,
            # legacy keeps the native reference-plane chain status (documented legacy gap)
            ('overlap', 'legacy'): [('REJECTED', 'INVALID_TOPOLOGY'), ('VALID', None),
                                    ('REJECTED', 'INVALID_TOPOLOGY')],
            ('overlap', 'normalized'): [('REJECTED', 'INVALID_TOPOLOGY')] * 3,
            ('overlap', 'robust'): [('REJECTED', 'AMBIGUOUS_MATERIAL'),
                                    ('REJECTED', 'AMBIGUOUS_MATERIAL'),
                                    ('REJECTED', 'INVALID_TOPOLOGY')],
            ('inverted', 'legacy'): [('VALID', None)] * 3,
            ('inverted', 'normalized'): [('VALID', None)] * 3,
            ('inverted', 'robust'): [('REJECTED', 'WINDING_CONSENSUS')] * 3,
        }
        meshes = {'single': single, 'overlap': overlap, 'inverted': inverted}
        for (name, mode), expected in cases.items():
            with self.subTest(mesh=name, mode=mode):
                records = verdicts(meshes[name](), mode)
                self.assertEqual([brief(r) for r in records], expected)
                self.assertEqual([r['slicer'] for r in records],
                                 ['planar', 'reference_plane', 'nonplanar'])
                for r in records:
                    self.assertEqual(r['contract'], gi.VALIDITY_CONTRACT)
                    self.assertEqual(r['mode'], mode)
                    self.assertEqual(r['usable'], r['verdict'] == 'VALID')
                    self.assertEqual(r['physical_status'], 'NOT_QUALIFIED')
                    json.dumps(r, allow_nan=False)

    def test_ambiguous_material_is_rejected_on_tilted_planes_and_patches(self):
        for direction, tilt in ((1, 10.0), (7, 20.0), (40, 5.0)):
            with self.subTest(direction=direction, tilt=tilt):
                result = rps.slice_at(rps.prepare_mesh(overlap()), direction, tilt, 5.0)
                self.assertTrue(result.usable)                 # native chain builder
                md = gi.prepare(overlap(), 'robust').mesh_data()
                record = gi.reference_plane_validity('robust', md, result)
                self.assertEqual(brief(record), ('REJECTED', 'AMBIGUOUS_MATERIAL'))
                ok = gi.reference_plane_validity('robust', rps.prepare_mesh(single()),
                                                 rps.slice_at(rps.prepare_mesh(single()),
                                                              direction, tilt, 5.0))
                self.assertEqual(brief(ok), ('VALID', None))
        # nonplanar winding consensus with a sloped surface patch (normal not vertical)
        for name, mesh, expected in (('single', single(), ('VALID', None)),
                                     ('inverted', inverted(), ('REJECTED', 'WINDING_CONSENSUS'))):
            with self.subTest(nonplanar=name):
                _, _, record = verdicts(mesh, 'robust', profile=ramp(), offset=3.0)
                self.assertEqual(brief(record), expected)
                self.assertEqual(record['details']['unoriented_segments'], 0)

    def test_native_rejection_is_never_upgraded(self):
        md = rps.prepare_mesh(single())
        for z, native, expected in ((10.0, 'DEGENERATE_SLICE', ('REJECTED', 'DEGENERATE')),
                                    (20.0, 'EMPTY_SLICE', ('EMPTY', None))):
            result = rps.slice_at(md, 1, 0.0, z)
            self.assertEqual(result.status, native)
            for mode in gi.MODES:
                with self.subTest(z=z, mode=mode):
                    record = gi.reference_plane_validity(mode, md, result)
                    self.assertEqual(brief(record), expected)
                    self.assertFalse(record['usable'])
                    self.assertEqual(record['checks'], ['native'])

    def test_validator_never_mutates_the_native_result(self):
        md = rps.prepare_mesh(overlap())
        result = rps.slice_at(md, 1, 0.0, 5.0)
        before = (result.status, result.usable, list(result.warnings))
        validator = gi.prepare(overlap(), 'robust').reference_plane_validator()
        shown, record = validator(md, result)
        self.assertEqual((result.status, result.usable, list(result.warnings)), before)
        self.assertIsNot(shown, result)
        self.assertEqual(shown.status, result.status)
        self.assertFalse(shown.usable)
        self.assertEqual(shown.warnings[:-1], result.warnings)
        self.assertIn('AMBIGUOUS_MATERIAL', shown.warnings[-1])
        self.assertEqual(validator.calls, 1)
        same, _ = validator(rps.prepare_mesh(single()), rps.slice_at(rps.prepare_mesh(single()),
                                                                    1, 0.0, 5.0))
        self.assertTrue(same.usable)

    def test_layer_sequence_gets_the_unified_flags(self):
        params = rls.SequenceParams(mode=rls.S0_PLANAR_XY, step_mm=2.0)
        for name, mesh, flagged in (('overlap', overlap(), True), ('single', single(), False)):
            with self.subTest(mesh=name):
                md = rps.prepare_mesh(mesh)
                seq = rls.generate_sequence(md, 'm', params)
                before = [l.geometric_status for l in seq.layers]
                validator = gi.SectionValidator('robust')
                records = gi.apply_to_layer_sequence(seq, validator, md)
                self.assertEqual(len(records), len(seq.layers))
                rejected = [l for l in seq.layers
                            if 'SECTION_AMBIGUOUS_MATERIAL' in l.warning_flags]
                self.assertEqual(bool(rejected), flagged)
                for l, old in zip(seq.layers, before):
                    if l in rejected and old == rls.GEOMETRY_OK:
                        self.assertEqual(l.geometric_status, rls.UNRESOLVED)
                    elif l not in rejected:
                        self.assertEqual(l.geometric_status, old)
                if flagged:
                    self.assertNotEqual(seq.status(), rls.GEOMETRY_OK)
                self.assertEqual(seq.section_validity['mode'], 'robust')

    def test_reason_classes(self):
        self.assertEqual(gi.reason_of({'SELF_INTERSECTION', 'ARRANGEMENT_AMBIGUOUS_MATERIAL'}),
                         'AMBIGUOUS_MATERIAL')
        self.assertEqual(gi.reason_of({'WINDING_CONSENSUS'}), 'WINDING_CONSENSUS')
        self.assertEqual(gi.reason_of({'INTERSECTING_CONTOURS',
                                       'ARRANGEMENT_TOUCHING_AT_POINT'}), 'INVALID_TOPOLOGY')
        self.assertEqual(gi.reason_of({'DEGENERATE_SLICE'}), 'DEGENERATE')
        self.assertEqual(gi.reason_of({'COINCIDENT_FACE', 'TANGENT_EDGE'}), 'DEGENERATE')
        self.assertEqual(gi.reason_of({'ARRANGEMENT_BUDGET_EXCEEDED'}), 'UNRESOLVED')
        self.assertEqual(gi.reason_of({'SOMETHING_NEW'}), 'UNRESOLVED')
        for error in (ValueError('x'), RuntimeError('x')):      # GEOMETRY-CLOSEOUT-02: no verdict
            with self.assertRaises(TypeError):
                gi.planar_validity('robust', error=error)
            with self.assertRaises(TypeError):
                gi.nonplanar_model_validity('robust', error)
        v, f = box()                                  # open box: the nonplanar model refusal
        md = rps.prepare_mesh(as_mesh(v, f[:-2]))
        with self.assertRaises(npl.NonplanarError) as caught:
            npl.build_sequence(md, npl.ProfileField.flat(), offsets=[5.0])
        for mode in gi.MODES:
            record = gi.nonplanar_model_validity(mode, caught.exception)
            self.assertEqual((record['native_status'], record['codes']) + brief(record),
                             ('UNRESOLVED', ['UNSUPPORTED_MESH'], 'REJECTED',
                              'INVALID_TOPOLOGY'))
            self.assertFalse(record['usable'])
        budget = gi.nonplanar_model_validity('robust', npl.NonplanarError('BUDGET_EXHAUSTED'))
        self.assertEqual(brief(budget), ('REJECTED', 'UNRESOLVED'))


# ============================================================================= knowledge
V1_DDL = """
CREATE TABLE knowledge_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE rules(rule_id TEXT PRIMARY KEY, level TEXT NOT NULL, action TEXT NOT NULL,
    catalogue_json TEXT NOT NULL, catalogue_sha256 TEXT NOT NULL, introduced_by TEXT NOT NULL);
CREATE TABLE observations(observation_id TEXT PRIMARY KEY, rule_id TEXT REFERENCES rules(rule_id),
    outcome TEXT NOT NULL, task TEXT NOT NULL, source_ref TEXT NOT NULL, model TEXT,
    model_file_sha256 TEXT, original_geometry_sha256 TEXT, prepared_geometry_sha256 TEXT,
    policy_sha256 TEXT, layer INTEGER, slice_z_mm REAL, deviation_mm REAL,
    evidence_level TEXT NOT NULL, physical_status TEXT NOT NULL, evidence_json TEXT NOT NULL);
"""


def make_v1_store(path):
    """A schema-1 file as GEOMETRY-REPAIR-02 wrote it (one rule, two observations)."""
    entry = gn.knowledge_records()[0]
    with contextlib.closing(sqlite3.connect(str(path))) as c, c:
        c.executescript(V1_DDL)
        c.executemany('INSERT INTO knowledge_meta VALUES (?, ?)',
                      [('schema_version', '1'), ('contract', 'GEOMETRY_REPAIR_KNOWLEDGE_V1')])
        text = gk._canonical(entry)
        c.execute('INSERT INTO rules VALUES (?, ?, ?, ?, ?, ?)',
                  (entry['rule'], entry['level'], entry['action'], text, gk._sha(text),
                   'GEOMETRY-REPAIR-01'))
        for i, task in enumerate(('GEOMETRY-REPAIR-01', 'GEOMETRY-REPAIR-02')):
            c.execute('INSERT INTO observations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                      (f'id{i}', entry['rule'], 'APPLIED', task, f'run{i}', 'm', None, 'g', 'h',
                       'p', None, None, 0.01, 'COMPUTED_GEOMETRY', 'NOT_QUALIFIED',
                       gk._canonical({'kind': 'mesh_repair', 'n': 1})))


class KnowledgeStoreV2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'store.sqlite'

    def collect(self, store, prep, source_ref, **kw):
        return gi.collect(store, prep, task='UNIT', source_ref=source_ref, tool='unit', **kw)

    def test_provenance_without_duplicate_evidence(self):
        prep = gi.prepare(as_mesh(*flap_box(0.01)), 'robust')
        validity = [gi.planar_validity('robust')]
        with gk.GeometryKnowledgeStore(self.path) as store:
            first = self.collect(store, prep, 'run-a', validity=validity, model='flap')
            self.assertEqual(first['observations_added'], first['observations'])
            self.assertEqual(first['rules']['inserted'], len(gi.knowledge_records()))
            again = self.collect(store, prep, 'run-a', validity=validity, model='flap')
            other = self.collect(store, prep, 'run-b', validity=validity, model='flap')
            self.assertEqual(again['observations_added'], 0)
            self.assertEqual(other['observations_added'], 0)
            counts = store.counts()
            self.assertEqual(counts['observations'], first['observations'])
            self.assertEqual(counts['collections'], 2)
            self.assertEqual(counts['observation_provenance'], 2 * first['observations'])
            o = store.find(rule_id=gi.SECTION_VALIDITY)[0]
            self.assertEqual(sorted(p['source_ref'] for p in store.provenance(
                o['observation_id'])), ['run-a', 'run-b'])
            export = store.export()
        with gk.GeometryKnowledgeStore(self.path) as store:
            self.assertEqual(store.export(), export)

    def test_retrieval_by_identity_rule_parameters_outcome_mode(self):
        robust = gi.prepare(overlap(), 'robust')
        normal = gi.prepare(as_mesh(*flap_box(0.01)), 'normalized')
        _, reference, _ = verdicts(overlap(), 'robust')
        with gk.GeometryKnowledgeStore(self.path) as store:
            self.collect(store, robust, 'r', validity=[reference], model='overlap')
            self.collect(store, normal, 'n', section=normal.section_normalizer().to_json(),
                         model='flap')
            geo = robust.record['original']['geometry_sha256']
            mine = store.find(geometry_sha256=geo)
            self.assertTrue(mine and all(o['model'] == 'overlap' for o in mine))
            rejected = store.find(rule_id=gi.SECTION_VALIDITY,
                                  outcome='REJECTED_AMBIGUOUS_MATERIAL')
            self.assertEqual(len(rejected), 1)
            self.assertEqual(rejected[0]['evidence']['slicer'], 'reference_plane')
            self.assertEqual({o['mode'] for o in store.find(mode='normalized')}, {'normalized'})
            self.assertEqual(store.find(rule_id=gn.DANGLING_FLAP_FACE)[0]['outcome'], 'APPLIED')
            by_value = store.find(parameters={'max_mesh_deviation_mm': 0.05})
            self.assertTrue(by_value and all(o['mode'] == 'robust' for o in by_value))
            self.assertEqual(store.find(parameters={'max_mesh_deviation_mm': 0.01}), [])
            nested = store.find(parameters={'normalization': {'max_flap_height_mm': 0.05}})
            self.assertEqual({o['mode'] for o in nested}, {'robust'})
            self.assertEqual(len(store.find(policy_sha256=normal.policy_sha256)),
                             len(store.find(mode='normalized')))
            self.assertEqual({o['mode'] for o in store.find(task='UNIT')},
                             {'robust', 'normalized'})
            summary = store.geometry_summary(geometry_sha256=geo)
            self.assertEqual(summary['tasks'], ['UNIT'])
        self.assertEqual(gi.lookup(self.path, geo)['observations'], len(mine))
        self.assertIsNone(gi.lookup(self.path, '0' * 64))
        self.assertIsNone(gi.lookup(Path(self.tmp.name) / 'missing.sqlite', geo))
        self.assertFalse((Path(self.tmp.name) / 'missing.sqlite').exists())

    def test_append_only_constraints_and_parameter_identity(self):
        with gk.GeometryKnowledgeStore(self.path) as store:
            prep = gi.prepare(single(), 'robust')
            self.collect(store, prep, 'r')
            c = store.connection
            for sql in ('UPDATE observations SET outcome = "X"', 'DELETE FROM observations',
                        'DELETE FROM rules', 'UPDATE collections SET task = "Y"',
                        'DELETE FROM observation_provenance', 'DELETE FROM parameter_sets'):
                with self.subTest(sql=sql), self.assertRaises(sqlite3.DatabaseError):
                    with c:
                        c.execute(sql)
            with self.assertRaises(sqlite3.IntegrityError):
                with c:
                    c.execute("INSERT INTO observations(observation_id, outcome, evidence_level, "
                              "physical_status, evidence_json) VALUES ('x', 'SAFE', "
                              "'PHYSICALLY_VALIDATED', 'QUALIFIED', '{}')")
            with self.assertRaises(gk.KnowledgeStoreError):
                store.register_parameters('X', {'a': 1}, expected_sha256='0' * 64)
            self.assertEqual(store.register_parameters('P', prep.policy.to_json()),
                             prep.policy_sha256)
            self.assertEqual(gk.parameters_sha256(gn.NormalizationPolicy().to_json()),
                             gn.NormalizationPolicy().sha256())
            with self.assertRaises(gk.KnowledgeStoreError):
                store.add_observation(outcome='X', task='T', source_ref='s', evidence={},
                                      slice_z_mm=math.nan)

    def test_v1_store_is_imported_read_only(self):
        v1 = Path(self.tmp.name) / 'v1.sqlite'
        make_v1_store(v1)
        before = v1.read_bytes()
        with self.assertRaises(gk.KnowledgeStoreError):
            gk.GeometryKnowledgeStore(v1)
        self.assertEqual(v1.read_bytes(), before)
        with gk.GeometryKnowledgeStore(self.path) as store:
            first = gk.import_v1_store(store, v1, source_ref='v1')
            second = gk.import_v1_store(store, v1, source_ref='v1')
            self.assertEqual((first['inserted'], first['observations_added']), (1, 1))
            self.assertEqual(first['observations_already_known'], 1)   # same content twice
            self.assertEqual(second['observations_added'], 0)
            [o] = store.observations()
            tasks = sorted(p['task'] for p in store.provenance(o['observation_id']))
            self.assertEqual(tasks, ['GEOMETRY-REPAIR-01', 'GEOMETRY-REPAIR-02'])
        self.assertEqual(v1.read_bytes(), before)

    def test_readonly_open_and_learning_db_refusal(self):
        missing = Path(self.tmp.name) / 'none.sqlite'
        with self.assertRaises(gk.KnowledgeStoreError):
            gk.GeometryKnowledgeStore.open_readonly(missing)
        self.assertFalse(missing.exists())
        with gk.GeometryKnowledgeStore(self.path) as store:
            self.collect(store, gi.prepare(single(), 'robust'), 'r')
        before = self.path.read_bytes()
        with gk.GeometryKnowledgeStore.open_readonly(self.path) as store:
            self.assertTrue(store.observations())
            with self.assertRaises(sqlite3.OperationalError):
                store.connection.execute("INSERT INTO knowledge_meta VALUES ('a', 'b')")
        self.assertEqual(self.path.read_bytes(), before)
        for bad in (Path(self.tmp.name) / 'learning_db' / 'x.sqlite',
                    Path(self.tmp.name) / 'fiveaxis_learning.sqlite'):
            with self.subTest(path=bad), self.assertRaises(gk.KnowledgeStoreError):
                gk.GeometryKnowledgeStore(bad)
            self.assertFalse(bad.exists())
        self.assertEqual(gk.default_store_path('/p'),
                         Path('/p/geometry_knowledge/geometry_knowledge.sqlite'))


# ============================================================================= workflows
def load_root_module(name):
    spec = importlib.util.spec_from_file_location(f'_gi01_{name}', REPO / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def stl(self, name, mesh):
        path = self.root / f'{name}.stl'
        mesh.export(str(path))
        return path

    def test_headless_prepares_validates_and_collects(self):
        headless = load_root_module('fiveaxis_headless')
        self.assertEqual(headless.GEOMETRY_MODES, gi.MODES)
        p = headless.parser()
        self.assertEqual(p.parse_args(['--generate', '1']).geometry_mode, 'legacy')
        with self.assertRaises(ValueError):
            headless.main(['--generate', '1', '--geometry-mode', 'robust'])   # no --stl
        path = self.stl('flap', as_mesh(*flap_box(0.01)))
        store = self.root / 'k.sqlite'
        args = p.parse_args(['--generate', '1', '--stl', str(path), '--geometry-mode', 'robust',
                             '--knowledge-store', str(store)])
        out = self.root / 'out'
        summary = headless.prepare_stl_geometry(args, out)
        self.assertEqual((summary['geometry_mode'], summary['decision']), ('robust', 'ACCEPTED'))
        self.assertEqual(summary['obstacle_mesh'], 'ORIGINAL_STL')
        record = json.loads((out / 'geometry_preparation.json').read_text(encoding='utf-8'))
        self.assertEqual(record['preparation']['mode'], 'robust')
        self.assertGreater(summary['knowledge']['observations_added'], 0)
        again = headless.prepare_stl_geometry(args, out)
        self.assertEqual(again['knowledge']['observations_added'], 0)
        bad = self.root / 'nan.stl'                  # fail closed: no output folder
        bad.write_text('solid t\nfacet normal 0 0 0\nouter loop\nvertex 0 0 0\n'
                       'vertex nan 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid t\n',
                       encoding='utf-8')
        args = p.parse_args(['--generate', '1', '--stl', str(bad), '--geometry-mode', 'robust'])
        with self.assertRaises(Exception):
            headless.prepare_stl_geometry(args, self.root / 'bad_out')
        self.assertFalse((self.root / 'bad_out').exists())

    def test_batch_modes_columns_and_knowledge(self):
        batch = load_root_module('batch_slice')
        models = [self.stl('box', single()), self.stl('overlap', overlap())]
        store = self.root / 'k.sqlite'

        def run(*flags):
            out = self.root / ('o' + str(len(list(self.root.glob('o*')))))
            argv = ['batch_slice.py', *map(str, models), '--layer-height', '1.0',
                    '--line-width', '1.0', '--out-root', str(out), *flags]
            cwd = os.getcwd()
            try:
                os.chdir(REPO)
                with mock.patch.object(sys, 'argv', argv), \
                        contextlib.redirect_stdout(io.StringIO()):
                    code = batch.main()
            finally:
                os.chdir(cwd)
            [folder] = list(out.iterdir())
            with (folder / 'models.csv').open(encoding='utf-8') as f:
                import csv
                rows = list(csv.DictReader(f))
            return code, folder, rows

        code, folder, rows = run()
        self.assertEqual(code, 1)                     # the overlap model fails
        self.assertNotIn('geometry_mode', rows[0])
        self.assertNotIn('geometry_mode', json.loads((folder / 'run.json').read_text()))
        legacy = [(r['status'], r['layers'], r['error'].split(':')[0]) for r in rows]
        code, folder, rows = run('--geometry-mode', 'robust', '--knowledge-store', str(store))
        self.assertEqual(code, 1)
        self.assertEqual([(r['status'], r['layers']) for r in rows],
                         [(s, n) for s, n, _ in legacy])
        self.assertEqual([(r['geometry_mode'], r['section_validity'], r['section_reason'])
                          for r in rows],
                         [('robust', 'VALID', ''),
                          ('robust', 'REJECTED', 'AMBIGUOUS_MATERIAL')])
        self.assertTrue((folder / '002_overlap' / 'section_validity.json').is_file())
        tried = json.loads((folder / '002_overlap' / 'section_corrections.json').read_text())
        self.assertFalse([r for t in tried for r in t['records'] if r['status'] == 'ACCEPTED'])
        self.assertFalse((folder / '001_box' / 'section_corrections.json').exists())
        first = json.loads((folder / '001_box' / 'knowledge.json').read_text())
        self.assertGreater(first['observations_added'], 0)
        code, folder, rows = run('--robust-geometry', '--knowledge-store', str(store))
        again = json.loads((folder / '001_box' / 'knowledge.json').read_text())
        self.assertEqual(again['observations_added'], 0)
        with gk.GeometryKnowledgeStore.open_readonly(store) as s:
            self.assertEqual(len(s.find(outcome='REJECTED_AMBIGUOUS_MATERIAL')), 1)
            self.assertEqual(s.counts()['collections'], 4)
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            with mock.patch.object(sys, 'argv', ['b', '--normalize-geometry',
                                                 '--geometry-mode', 'robust']):
                batch.main()


if __name__ == '__main__':
    unittest.main()
