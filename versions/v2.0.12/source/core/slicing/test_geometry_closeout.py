"""GEOMETRY-CLOSEOUT-01: model files under stl/, atomic knowledge writes, merge and failure
stages of the knowledge store, collection of refused models and perimeter records, option
propagation, the fail-closed branches of the perimeter normalization, and (GEOMETRY-CLOSEOUT-02)
which errors are a verdict on a geometry and which are input, I/O, storage or program errors."""
import contextlib
import csv
import importlib.util
import io
import json
import os
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path
from unittest import mock

import numpy as np
import trimesh

from core import mesh_io
from core import model_errors as me
from core import model_files as mf
from core.slicing import geometry_integration as gi
from core.slicing import geometry_knowledge as gk
from core.slicing import geometry_preprocess as gp
from core.slicing import perimeter_normalization as pn
from core.slicing import perimeter_offset as po
from core.slicing import planar_contours as pc
from core.slicing import test_perimeter_normalization as fx

REPO = Path(__file__).resolve().parents[5]
D, TAU = fx.D, fx.TAU


def load_root_module(name):
    spec = importlib.util.spec_from_file_location(f'_gc01_{name}', REPO / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ascii_stl(path, mesh):
    lines = ['solid t']
    for triangle in np.asarray(mesh.vertices)[np.asarray(mesh.faces)].tolist():
        lines += ['facet normal 0 0 0', 'outer loop',
                  *('vertex {!r} {!r} {!r}'.format(*v) for v in triangle), 'endloop', 'endfacet']
    path.write_text('\n'.join(lines + ['endsolid t', '']), encoding='utf-8')
    return path


class TemporaryFolder:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def batch(self, *arguments):
        """batch_slice.main in the repository; results under ``self.root``."""
        batch = load_root_module('batch_slice')
        out = self.root / f'out{len(list(self.root.glob("out*")))}'
        argv = ['batch_slice.py', *map(str, arguments), '--layer-height', '0.4', '--out-root',
                str(out)]
        cwd = os.getcwd()
        try:
            os.chdir(REPO)
            with mock.patch.object(sys, 'argv', argv), \
                    mock.patch.object(sys, 'path', list(sys.path)), \
                    contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                code = batch.main()
        finally:
            os.chdir(cwd)
        [folder] = out.iterdir()
        with (folder / 'models.csv').open(encoding='utf-8') as f:
            return code, folder, list(csv.DictReader(f))


# ============================================================================= model files
class ModelFileTests(TemporaryFolder, unittest.TestCase):
    def touch(self, *names):
        for name in names:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'')

    def names(self):
        return [p.relative_to(self.root).as_posix() for p in mf.discover_models(self.root)]

    def test_discovery_order_and_legacy_fallback(self):
        self.assertEqual(self.names(), [])
        self.touch('b.stl', 'C.STL', 'a.Stl', 'notes.txt', '.hidden.stl', 'sub/x.stl')
        (self.root / 'folder.stl').mkdir()
        self.assertEqual(self.names(), ['a.Stl', 'b.stl', 'C.STL'])       # legacy root
        (self.root / 'stl').mkdir()
        self.assertEqual(self.names(), ['a.Stl', 'b.stl', 'C.STL'])       # empty stl/
        self.touch('stl/Zebra.stl', 'stl/alma.STL', 'stl/mező.stl', 'stl/x.3mf')
        self.assertEqual(self.names(), ['stl/alma.STL', 'stl/mező.stl', 'stl/Zebra.stl'])

    def test_find_model_and_dialog_folder(self):
        self.assertIsNone(mf.find_model(self.root, 'm.stl'))
        self.assertEqual(mf.model_directory(self.root), self.root)
        self.touch('m.stl')
        self.assertEqual(mf.find_model(self.root, 'm.stl'), self.root / 'm.stl')
        self.touch('stl/m.stl')
        self.assertEqual(mf.find_model(self.root, 'm.stl'), self.root / 'stl' / 'm.stl')
        self.assertEqual(mf.model_directory(self.root), self.root / 'stl')

    def test_sphere_script_default_follows_the_same_rule(self):
        program = (f'import sys; sys.path.insert(0, {str(REPO)!r}); '
                   'import sphere_fast_calibration as s; print(s.DEFAULT_STL)')
        result = subprocess.run([sys.executable, '-E', '-B', '-c', program], cwd=self.root,
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        self.assertEqual(Path(result.stdout.strip()),
                         mf.find_model(REPO, 'modellsphere.stl')
                         or REPO / 'stl' / 'modellsphere.stl')

    def test_batch_discovers_models_only_without_arguments(self):
        models = [self.root / 'a.stl', self.root / 'B.STL']
        for path in models:
            ascii_stl(path, trimesh.creation.box((5, 5, 0.8)))
        with mock.patch.object(mf, 'discover_models', return_value=models) as discover:
            code, _, rows = self.batch()
            discover.assert_called_once_with(REPO)
            self.assertEqual((code, [r['model'] for r in rows]), (0, [str(p) for p in models]))
            discover.reset_mock()
            code, _, rows = self.batch(models[1])
            discover.assert_not_called()
            self.assertEqual([r['model'] for r in rows], [str(models[1])])
            discover.return_value = []
            with self.assertRaises(SystemExit):
                self.batch()


# ============================================================================= knowledge store
def content(path):
    with gk.GeometryKnowledgeStore.open_readonly(path) as store:
        return store.export()


class KnowledgeStoreTests(TemporaryFolder, unittest.TestCase):
    def store(self, name='k.sqlite'):
        store = gk.GeometryKnowledgeStore(self.root / name)
        self.addCleanup(store.close)
        return store

    def fill(self, name, outcome='VALID', *, task='T', rules=None):
        with gk.GeometryKnowledgeStore(self.root / name) as store:
            store.register_rules(rules or gi.knowledge_records(), 'GI')
            store.register_parameters('P', {'a': name})
            store.add_observation(outcome=outcome, task=task, source_ref=name, evidence={'n': 1},
                                  rule_id=gi.SECTION_VALIDITY, slice_z_mm=0.1, layer=3)
            store.add_observation(outcome='COMMON', task=task, source_ref=name, evidence={})
        return self.root / name

    def test_transaction_is_all_or_nothing(self):
        store = self.store()
        with self.assertRaises(RuntimeError):
            with store.transaction():
                store.register_rules(gi.knowledge_records(), 'GI')
                with store.transaction():              # nested: part of the outer one
                    store.add_observation(outcome='X', task='T', source_ref='s', evidence={})
                self.assertEqual(store.counts()['observations'], 1)
                raise RuntimeError
        self.assertEqual(set(store.counts().values()), {0})
        with store.transaction():
            store.add_observation(outcome='X', task='T', source_ref='s', evidence={})
        with gk.GeometryKnowledgeStore.open_readonly(store.path) as other:
            self.assertEqual(other.counts()['observations'], 1)           # committed

    def test_failed_collection_stores_nothing(self):
        store = self.store()
        prep = gi.prepare(trimesh.creation.box((5, 5, 5)), 'robust', source={'file': 'b.stl'})
        real, calls = store.add_observation, []

        def fail_late(**kwargs):
            calls.append(real(**kwargs))
            if len(calls) == 2:
                raise gk.KnowledgeStoreError('test')
            return calls[-1]
        with mock.patch.object(store, 'add_observation', side_effect=fail_late):
            with self.assertRaises(gk.KnowledgeStoreError):
                gi.collect(store, prep, task='T', source_ref='s', tool='t')
        self.assertEqual((len(calls), set(store.counts().values())), (2, {0}))
        result = gi.collect(store, prep, task='T', source_ref='s', tool='t')
        self.assertEqual(result['observations_added'], result['observations'])

    def test_merge_keeps_identity_provenance_and_source(self):
        a, b = self.fill('a.sqlite'), self.fill('b.sqlite', 'EMPTY', task='U')
        before, raw = content(a), b.read_bytes()
        other = content(b)
        with gk.GeometryKnowledgeStore(a) as store:
            first = gk.merge_store(store, b)
            second = gk.merge_store(store, b)
            self.assertEqual(store.connection.execute('PRAGMA integrity_check').fetchone(),
                             ('ok',))
            self.assertEqual(store.connection.execute('PRAGMA foreign_key_check').fetchall(), [])
            [common] = store.find(outcome='COMMON')
            self.assertEqual(sorted(p['task'] for p in store.provenance(
                common['observation_id'])), ['T', 'U'])
        n = len(gi.knowledge_records())
        self.assertEqual(first, {
            'rules': {'source': n, 'added': 0, 'known': n},
            'parameter_sets': {'source': 1, 'added': 1, 'known': 0},
            'collections': {'source': 1, 'added': 1, 'known': 0},
            'observations': {'source': 2, 'added': 1, 'known': 1},
            'observation_provenance': {'source': 2, 'added': 2, 'known': 0}})
        self.assertEqual({v['added'] for v in second.values()}, {0})
        after = content(a)
        for key in ('rules', 'parameter_sets', 'collections', 'observations',
                    'observation_provenance'):
            for part in (before, other):               # nothing lost, nothing rewritten
                missing = [x for x in part[key] if x not in after[key]]
                if key == 'rules':
                    missing = [x for x in missing if part is before]
                self.assertEqual(missing, [], key)
        self.assertEqual(b.read_bytes(), raw)

    def test_lookup_survives_a_damaged_store(self):
        broken = self.root / 'broken.sqlite'
        broken.write_bytes(b'not a database' * 100)
        self.assertIsNone(gi.lookup(broken, '0' * 64))

    def test_merge_refusals_leave_the_target_unchanged(self):
        a = self.fill('a.sqlite')
        changed = [{**gi.knowledge_records()[-1], 'tolerance': 'other'}]
        rule = self.fill('rule.sqlite', 'EMPTY', rules=changed)
        forged = self.fill('forged.sqlite', 'EMPTY')
        link = sqlite3.connect(str(forged))
        link.execute('DROP TRIGGER append_only_update_observations')
        link.execute("UPDATE observations SET outcome = 'VALID' WHERE outcome = 'EMPTY'")
        link.commit()
        link.close()
        broken = self.root / 'broken.sqlite'
        broken.write_bytes(b'not a database')
        learning = self.root / 'learning_db'
        learning.mkdir()
        shadow = learning / 'x.sqlite'
        shadow.write_bytes(self.fill('b.sqlite').read_bytes())
        before = content(a)
        with gk.GeometryKnowledgeStore(a) as store:
            for path in (rule, forged, a, shadow, self.root / 'missing.sqlite'):
                with self.subTest(path=path.name), self.assertRaises(gk.KnowledgeStoreError):
                    gk.merge_store(store, path)
            with self.assertRaises(sqlite3.DatabaseError):
                gk.merge_store(store, broken)
        self.assertEqual(content(a), before)
        self.assertFalse((self.root / 'missing.sqlite').exists())


# ============================================================================= failure stages
class StageTests(unittest.TestCase):
    LEVELS = {r['rule']: r['level'] for r in gi.knowledge_records() + pn.knowledge_records()}

    def stage(self, rule, outcome, **evidence):
        return gk.classify({'rule_id': rule, 'outcome': outcome, 'evidence': evidence},
                           self.LEVELS.get(rule))

    def test_stages_of_failures(self):
        zero = 'INVALID_OFFSET_RING:ZERO_LENGTH_EDGE'
        for expected, args, evidence in (
                ('mesh', (gp.FINITE_COORDINATE_VALIDATION, 'INVALID'), {}),
                ('mesh', (None, 'REJECTED'), {'kind': 'model', 'first_fault': None}),
                ('section', (gi.SECTION_VALIDITY, 'REJECTED_INVALID_TOPOLOGY'),
                 {'codes': ['AMBIGUOUS_VERTEX']}),
                ('section', ('SECTION_ARRANGEMENT_V1', 'AMBIGUOUS_MATERIAL'), {}),
                ('section', (None, 'ERROR'), {'kind': 'model', 'first_fault': {
                    'code': 'BRANCHED_GRAPH', 'layer': 0}}),
                # an inset failure is recorded under the section rule: the contour was valid
                ('offset', (gi.SECTION_VALIDITY, 'REJECTED_UNRESOLVED'), {'codes': [zero]}),
                ('offset', (None, 'ERROR'), {'kind': 'model', 'first_fault': {'code': zero}}),
                ('offset', (None, 'MATH10_REJECTED'), {'kind': 'offset_failure',
                                                       'codes': [zero]}),
                ('offset', (pn.AMBIGUOUS_CONTACT, pn.REJECTED), {'kind': 'offset_event'})):
            with self.subTest(args=args):
                self.assertEqual(self.stage(*args, **evidence), (expected, gk.FAILURE))

    def test_every_offset_error_code_is_an_offset_failure(self):
        source = Path(po.__file__).read_text(encoding='utf-8')
        codes = {line.split("'")[1] for line in source.splitlines() if "_fail('" in line}
        self.assertEqual(codes, set(gk._OFFSET_CODES))

    def test_what_is_not_a_failure(self):
        self.assertEqual(self.stage('DANGLING_FLAP_FACE_V1', 'REJECTED', kind='mesh_repair'),
                         ('mesh', gk.REPAIR_REJECTED))
        for change in ('VANISHED_ISLAND', 'SPLIT_ISLAND', 'DROPPED_RING'):
            self.assertEqual(self.stage(pn.TOPOLOGY_CHANGE, pn.REPORTED, kind='offset_topology',
                                        change=change), ('offset', gk.REPORTED))
        self.assertEqual(self.stage('SECTION_ARRANGEMENT_V1', 'RECONSTRUCTED'),
                         ('section', gk.COMPUTED))
        self.assertEqual(self.stage(None, 'SLICED_GEOMETRY_ONLY', kind='model'),
                         ('model', gk.COMPUTED))


# ============================================================================= collection
class CollectionTests(TemporaryFolder, unittest.TestCase):
    PROVENANCE = {'task': 'T', 'source_ref': 's', 'tool': 't'}

    def prism(self):
        """The inset of its corner cut has an edge below tau: only the offset stage fails."""
        path = self.root / 'prism.stl'
        ring = fx.material(fx.chamfer(5e-7)) - (20.2, 12.2)
        fx.SlicerTests.prism(ring, 0.75).export(path)
        return path

    def far_box(self):
        mesh = trimesh.creation.box((10, 10, 10))
        mesh.apply_translation((2.0 ** 40, 0, 0))        # 10 mm features, ulp 1.2e-4 mm
        return ascii_stl(self.root / 'far.stl', mesh)

    def flat(self):
        return ascii_stl(self.root / 'flat.stl',
                         trimesh.Trimesh([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)]))

    def refuse(self, path, mode):
        with self.assertRaises(ValueError) as ctx:
            gi.prepare_file(path, mode)
        return gi.rejection(path, mode, ctx.exception)

    def test_rejected_models_are_collected_once(self):
        far, flat = self.refuse(self.far_box(), 'robust'), self.refuse(self.flat(), 'normalized')
        self.assertIsNotNone(far['preprocess'])
        self.assertIsNone(flat['preprocess'])
        with gk.GeometryKnowledgeStore(self.root / 'k.sqlite') as store:
            for expected in (3, 0):
                added = sum(gi.collect_rejection(store, r, **self.PROVENANCE)['observations_added']
                            for r in (far, flat))
                self.assertEqual(added, expected)
            self.assertEqual([(o['model'], o['mode'], o['model_file_sha256'], o['physical_status'])
                              for o in store.find(mode='normalized')],
                             [('flat.stl', 'normalized', flat['source']['file_sha256'],
                               'NOT_QUALIFIED')])
            [validation] = store.find(rule_id=gp.FINITE_COORDINATE_VALIDATION)
            self.assertEqual((validation['outcome'], validation['policy_sha256']),
                             ('INVALID', gp.RobustnessPolicy().sha256()))
            self.assertEqual(store.stage_summary(),
                             [{'stage': 'mesh', 'result': gk.FAILURE, 'observations': 3}])

    def test_what_is_not_a_geometry_verdict_is_not_collected(self):
        flat = self.flat()
        for path, mode, error in ((flat, 'legacy', ValueError('x')),
                                  (flat, 'robust', RuntimeError('program error')),
                                  (flat, 'robust', MemoryError()),
                                  (flat, 'robust', None),
                                  (self.root / 'missing.stl', 'robust', ValueError('x')),
                                  (REPO / 'VERSION', 'robust', ValueError('not an STL'))):
            with self.subTest(path=path.name, mode=mode, error=error):
                self.assertIsNone(gi.rejection(path, mode, error))
        unreadable = ValueError('unreadable')
        unreadable.__cause__ = PermissionError('x')
        self.assertIsNone(gi.rejection(flat, 'robust', unreadable))

    def test_perimeter_record_is_collected_with_its_rules_and_policy(self):
        normalizer = pn.PerimeterNormalizer()
        fx.offset([fx.material(fx.chamfer(0.5 * TAU)), fx.box(30, 0, 50, 0.3)],
                  normalizer=normalizer.at(4, 0.9))
        record = normalizer.to_json()
        prep = gi.prepare(trimesh.creation.box((5, 5, 5)), 'robust', source={'file': 'b.stl'})
        with gk.GeometryKnowledgeStore(self.root / 'k.sqlite') as store:
            plain = gi.collect(store, prep, **self.PROVENANCE)
            self.assertEqual(len(store.rules()), len(gi.knowledge_records()))
            full = gi.collect(store, prep, perimeter=record, **self.PROVENANCE)
            self.assertEqual(full['observations'], plain['observations'] + 3)
            self.assertEqual(full['observations_added'], 3)
            self.assertEqual({r['rule']: r['introduced_by'] for r in store.rules()
                              if r['rule'].startswith('OFFSET_')},
                             dict.fromkeys(pn.RULE_IDS, pn.INTRODUCED_BY))
            found = store.find(policy_sha256=record['policy_sha256'])
            self.assertEqual({(o['rule_id'], o['outcome'], o['layer'], o['mode'],
                               o['original_geometry_sha256']) for o in found},
                             {(r, s, 4, 'robust', prep.identity()['original_geometry_sha256'])
                              for r, s in ((pn.RESIDUAL_EDGE, pn.ACCEPTED),
                                           (pn.CERTIFICATE, pn.ACCEPTED),
                                           (pn.TOPOLOGY_CHANGE, pn.REPORTED))})

    def test_batch_collects_stages_rejections_and_perimeter_events(self):
        path, far = self.prism(), self.far_box()
        store = self.root / 'k.sqlite'
        common = (path, far, '--geometry-mode', 'robust', '--knowledge-store', store)

        def stages():
            with gk.GeometryKnowledgeStore.open_readonly(store) as s:
                return {(x['stage'], x['result']): x['observations'] for x in s.stage_summary()}
        code, folder, rows = self.batch(*common)
        self.assertEqual((code, [r['status'] for r in rows]), (1, ['ERROR', 'ERROR']))
        self.assertTrue((folder / '002_far' / 'knowledge.json').is_file())
        first = stages()
        self.assertEqual(first[('mesh', gk.FAILURE)], 2)          # far: model + validation
        self.assertEqual(first[('offset', gk.FAILURE)], 2)        # prism: model + section
        self.assertNotIn(('section', gk.FAILURE), first)
        code, folder, rows = self.batch(*common)                  # the same evidence again
        self.assertEqual(stages(), first)
        code, folder, rows = self.batch(*common, '--perimeter-normalization')
        self.assertEqual([r['status'] for r in rows], ['SLICED_GEOMETRY_ONLY', 'ERROR'])
        with gk.GeometryKnowledgeStore.open_readonly(store) as s:
            self.assertEqual(len(s.find(rule_id=pn.RESIDUAL_EDGE, outcome=pn.ACCEPTED)), 2)
            self.assertIn('batch_slice.py --geometry-mode robust --perimeter-normalization',
                          {c['tool'] for c in s.collections()})

    def test_perimeter_normalization_is_offered_only_where_perimeters_are_made(self):
        """The headless run samples machine poses and the GUI shows sections: neither makes
        perimeters, so neither has the option."""
        headless = load_root_module('fiveaxis_headless')
        options = [s for a in headless.parser()._actions for s in a.option_strings]
        self.assertIn('--geometry-mode', options)
        self.assertFalse([o for o in options if 'perimeter' in o])
        sources = [REPO / 'fiveaxis_headless.py',
                   *sorted((Path(gi.__file__).parents[1] / 'ui').glob('*.py'))]
        for path in sources:
            if not path.name.startswith('test_'):
                text = path.read_text(encoding='utf-8')
                for name in ('perimeter_normalization', 'generate_planar_segments'):
                    self.assertNotIn(name, text, path.name)


# ============================================================================= error categories
class ErrorCategoryTests(TemporaryFolder, unittest.TestCase):
    """GEOMETRY-CLOSEOUT-02: only an explicit type makes an error a verdict on a geometry."""

    PROVENANCE = CollectionTests.PROVENANCE
    flat = CollectionTests.flat

    def file(self, name, data):
        path = self.root / name
        path.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))
        return path

    def box(self, name='box.stl', size=(5, 5, 2)):
        path = self.root / name
        trimesh.creation.box(size).export(path)
        return path

    def load_error(self, path):
        with self.assertRaises(ValueError) as ctx:          # as every caller always expected
            mesh_io.load_stl(path)
        return ctx.exception

    def counts(self, store):
        with gk.GeometryKnowledgeStore.open_readonly(store) as s:
            return {o['model'] for o in s.observations()}, s.counts()['observations']

    def test_refusals_of_load_stl_are_typed(self):
        nan = bytearray(trimesh.creation.box().export(file_type='stl'))
        struct.pack_into('<f', nan, 84 + 12, float('nan'))
        line = ('solid c\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 1 1\n'
                'vertex 2 2 2\nendloop\nendfacet\nendsolid c\n')
        for path, codes in ((self.file('empty.stl', 'solid e\nendsolid e\n'), ('EMPTY_MESH',)),
                            (self.file('nan.stl', bytes(nan)), ('NONFINITE_COORDINATE',)),
                            (self.file('line.stl', line), ('ZERO_AREA_ONLY',)),
                            (self.flat(), ('ZERO_HEIGHT',))):
            with self.subTest(path.name):
                error = self.load_error(path)
                self.assertIs(type(error), me.ModelGeometryError)
                self.assertEqual((me.geometry_codes(error), me.category(error)),
                                 (codes, me.GEOMETRY))
                rejected = gi.rejection(path, 'robust', error)
                self.assertEqual((rejected['codes'], rejected['model']), (list(codes), path.name))
                self.assertIsNone(gi.rejection(path, 'legacy', error))
        for path, code in ((self.file('a.obj', 'v 0 0 0\n'), 'UNSUPPORTED_FILE_TYPE'),
                           (self.file('part.stl', 'solid x\nfacet'), 'MALFORMED_STL'),
                           (self.file('text.stl', 'not an STL'), 'MALFORMED_STL'),
                           (self.file('bytes.stl', b'\xff' * 90), 'MALFORMED_STL')):
            with self.subTest(path.name):
                error = self.load_error(path)
                self.assertIs(type(error), me.ModelInputError)
                self.assertEqual((error.code, me.category(error)), (code, me.INPUT))
                self.assertIsNone(gi.rejection(path, 'robust', error))

    def test_unreadable_file_is_an_io_error(self):
        path = self.box()
        with mock.patch.object(Path, 'open', side_effect=PermissionError('no')):
            error = self.load_error(path)
        self.assertIs(type(error), me.ModelReadError)
        self.assertEqual((me.category(error), me.geometry_codes(error)), (me.IO, ()))
        self.assertIn('Az STL fájl nem olvasható: no', str(error))
        self.assertIsNone(gi.rejection(path, 'robust', error))
        with self.assertRaises(FileNotFoundError) as ctx:
            mesh_io.load_stl(self.root / 'missing.stl')
        self.assertEqual(me.category(ctx.exception), me.IO)

    def test_category_depends_on_the_type_only(self):
        geometry, unknown = me.ModelGeometryError, 'SOMETHING_NEW'
        chained = ValueError('x')
        chained.__cause__ = geometry('ZERO_HEIGHT', 'x')

        def preprocess(*codes):
            return gp.GeometryPreprocessError({'validation': {'codes': list(codes)}})
        topology = [{'component': 0, 'code': 'SELF_INTERSECTION'}]
        for expected, errors in {
                me.GEOMETRY: [geometry('ZERO_HEIGHT', 'x'), geometry(('EMPTY_MESH',), 'x'),
                              preprocess('NONFINITE_COORDINATE', 'NONFINITE_EXTENT'),
                              preprocess('COORDINATE_PRECISION_INSUFFICIENT'),
                              pc.ContourTopologyError(topology),
                              po.PerimeterOffsetError(topology)],
                me.INPUT: [me.ModelInputError('MALFORMED_STL', 'x')],
                me.IO: [OSError('x'), PermissionError('x'), me.ModelReadError('x')],
                me.STORAGE: [gk.KnowledgeStoreError('x'), sqlite3.OperationalError('x'),
                             sqlite3.DatabaseError('x')],
                me.PROGRAM: [ValueError('x'), chained, KeyError('x'), MemoryError(),
                             geometry(unknown, 'x'), geometry((), 'x'),
                             geometry(('ZERO_HEIGHT', unknown), 'x'), preprocess(),
                             preprocess('INVALID_ARRAY'), preprocess('INVALID_FACE_INDEX'),
                             preprocess('MESH_DATA_GEOMETRY_MISMATCH'),
                             preprocess('NONFINITE_COORDINATE', 'INVALID_FACE_INDEX')]}.items():
            for error in errors:
                with self.subTest(expected, error=repr(error)):
                    self.assertEqual(me.category(error), expected)
                    verdict = expected == me.GEOMETRY and isinstance(error, geometry)
                    self.assertEqual(gi.rejection(self.flat(), 'robust', error) is not None,
                                     verdict)

    def test_program_error_in_the_reader_keeps_its_type(self):
        path = self.file('a.stl', 'solid x\nendsolid x\n')
        with mock.patch.object(mesh_io, '_read_ascii_vertices', side_effect=ValueError('bug')):
            error = self.load_error(path)
        self.assertIs(type(error), ValueError)
        self.assertEqual((str(error), me.category(error)), ('bug', me.PROGRAM))

    def test_earlier_evidence_stays_as_it_is(self):
        flat, store = self.flat(), self.root / 'k.sqlite'
        rejected = gi.rejection(flat, 'robust', self.load_error(flat))
        with gk.GeometryKnowledgeStore(store) as s:         # as GEOMETRY-CLOSEOUT-01 stored it
            s.add_observation(task='OLD', source_ref='old', rule_id=None, outcome='REJECTED',
                              mode='robust', model='flat.stl',
                              model_file_sha256=rejected['source']['file_sha256'],
                              evidence={'kind': 'model', 'first_fault': None,
                                        'error': 'ValueError', 'message': rejected['message']})
            [old] = s.observations()
            for added in (1, 0):
                result = gi.collect_rejection(s, rejected, **self.PROVENANCE)
                self.assertEqual(result['observations_added'], added)
            self.assertIn(old, s.observations())
            self.assertEqual(len(s.observations()), 2)

    def test_batch_unexpected_error_is_no_evidence(self):
        good, bad, store = self.box(), self.box('bad.stl'), self.root / 'k.sqlite'
        from core import slicer
        generate = slicer.generate_planar_segments
        broken = self.file('broken.stl', 'solid x\nfacet')
        for error, category in ((ValueError('bug'), me.PROGRAM), (KeyError('bug'), me.PROGRAM),
                                (OSError('disk'), me.IO)):
            with self.subTest(category, error=repr(error)), \
                    mock.patch.object(slicer, 'generate_planar_segments',
                                      side_effect=[error, generate(mesh_io.load_stl(good))]):
                code, folder, rows = self.batch(bad, broken, self.root / 'no.stl', good,
                                                '--geometry-mode', 'robust',
                                                '--knowledge-store', store)
            self.assertEqual(code, 1)
            self.assertEqual([(r['status'], r['error_category']) for r in rows],
                             [('ERROR', category), ('ERROR', me.INPUT), ('ERROR', me.IO),
                              ('SLICED_GEOMETRY_ONLY', '')])
            self.assertEqual([r['section_validity'] for r in rows[:3]], ['NOT_EVALUATED'] * 3)
            self.assertEqual([p.parent.name for p in sorted(folder.glob('*/knowledge.json'))],
                             ['004_box'])
            self.assertEqual(self.counts(store)[0], {'box.stl'})

    def test_batch_geometry_refusals_are_evidence(self):
        thin, store = self.box('thin.stl', (0.1, 5, 2)), self.root / 'k.sqlite'
        code, _, rows = self.batch(thin, '--geometry-mode', 'robust', '--knowledge-store', store)
        self.assertEqual((code, rows[0]['status'], rows[0]['error_category']),
                         (1, 'ERROR', me.GEOMETRY))
        self.assertIn('No extruding segments', rows[0]['error'])
        with gk.GeometryKnowledgeStore.open_readonly(store) as s:
            [model] = [o for o in s.observations() if o['evidence'].get('kind') == 'model']
        self.assertEqual((model['outcome'], model['evidence']['first_fault']),
                         ('ERROR', {'code': 'NO_EXTRUDING_SEGMENTS'}))
        code, _, rows = self.batch(thin)                     # legacy output: no new column
        self.assertNotIn('error_category', rows[0])

    def test_batch_goes_on_after_a_storage_fault(self):
        first, second, store = self.box('a.stl'), self.box('b.stl'), self.root / 'k.sqlite'
        real = gk.GeometryKnowledgeStore.add_observation
        fault = [sqlite3.OperationalError('disk is full')]

        def add(*args, **kwargs):
            if fault:
                raise fault.pop()
            return real(*args, **kwargs)
        with mock.patch.object(gk.GeometryKnowledgeStore, 'add_observation', add):
            code, folder, rows = self.batch(first, second, '--geometry-mode', 'robust',
                                            '--knowledge-store', store)
        self.assertEqual(code, 1)
        self.assertEqual([(r['status'], r['error_category']) for r in rows],
                         [('SLICED_GEOMETRY_ONLY', '')] * 2)
        self.assertEqual([r['knowledge_error'] for r in rows],
                         ['OperationalError: disk is full', ''])
        self.assertEqual(self.counts(store)[0], {'b.stl'})
        record = json.loads((folder / 'knowledge_store.json').read_text(encoding='utf-8'))
        self.assertEqual(record['storage_errors'], 1)

    def test_failed_commit_is_rolled_back(self):
        class Connection:
            def __init__(self, real):
                self.real, self.fail = real, True

            def __getattr__(self, name):
                return getattr(self.real, name)

            def commit(self):
                if self.fail:
                    raise sqlite3.OperationalError('database or disk is full')
                self.real.commit()
        with gk.GeometryKnowledgeStore(self.root / 'k.sqlite') as store:
            connection = store.connection = Connection(store.connection)
            add = dict(task='T', source_ref='s', rule_id=None, outcome='X', evidence={})
            with self.assertRaises(sqlite3.OperationalError):
                with store.transaction():
                    store.add_observation(model='lost', **add)
            self.assertFalse(store.connection.in_transaction)
            connection.fail = False
            with store.transaction():
                store.add_observation(model='kept', **add)
        self.assertEqual(self.counts(self.root / 'k.sqlite')[0], {'kept'})


# ============================================================================= perimeter rules
class PerimeterFailClosedTests(unittest.TestCase):
    """Branches of PerimeterNormalizer.resolve that no real inset reaches: rings that are not
    the inset of ``source`` are handed over under a ZERO_LENGTH_EDGE error."""

    SOURCE = [fx.box(0, 0, 60, 60)]

    def resolve(self, *rings, source=SOURCE, tau=TAU):
        self.normalizer = pn.PerimeterNormalizer().at(7, 1.5)
        error = po.PerimeterOffsetError([{'component': 0, 'code': pn.ELIGIBLE_CODE}])
        exact = [[(Fraction(float(x)), Fraction(float(y))) for x, y in r] for r in rings]
        return self.normalizer.resolve(exact, error, [np.array(r, float) for r in source], D, tau)

    def refused(self, reason, *rings, **kw):
        with self.assertRaises(po.PerimeterOffsetError) as ctx:
            self.resolve(*rings, **kw)
        self.assertEqual([d['code'] for d in ctx.exception.diagnostics],
                         [pn.ELIGIBLE_CODE, 'PERIMETER_NORMALIZATION_' + reason])
        record = self.normalizer.to_json()
        self.assertEqual(record['counts'], {'sections': 1, 'sections_rejected': 1})
        [event] = record['events']
        self.assertEqual((event['rule'], event['status'], event['reason'], event['layer']),
                         (pn.RESIDUAL_EDGE, pn.REJECTED, reason, 7))
        return event

    @staticmethod
    def chamfer(dx=5.0):
        return [(x + dx, y + 5.0) for x, y in fx.chamfer(0.5 * TAU)]

    def test_short_edge_at_a_reflex_corner_is_not_removable(self):
        c = 0.3 * TAU                           # two right turns: removal would leave the inset
        self.refused('NOT_REMOVABLE', [(5, 5), (25, 5), (25, 15), (15 + c, 15), (15, 15 + c),
                                       (15, 25), (5, 25)])

    def test_normalized_rings_are_validated(self):
        event = self.refused('NOT_VALIDATED', self.chamfer(), fx.box(20, 8, 40, 12))
        self.assertEqual(event['validation_codes'], ['INTERSECTING_CONTOURS'])

    def test_ring_that_falls_below_the_resolution_is_not_lost(self):
        s, c = 4.1 * TAU, 0.7 * TAU
        ring = [(0, 0), (s, 0), (s, s - c), (s - c, s), (0, s)]
        shift = 2.0 ** -10                      # keeps the coordinates exact enough
        event = self.refused('NOT_VALIDATED', [(x + shift, y + shift) for x, y in ring],
                             source=[fx.box(-1, -1, 1, 1)])
        self.assertEqual(event['validation_codes'], ['RING_LOST'])

    def test_certificate_violation_refuses_the_section(self):
        near = [fx.box(4.9, 4.9, 25.1, 17.1)]               # only 0.1 mm of material outside
        event = self.refused('CERTIFICATE', self.chamfer(), source=near)
        self.assertIn('CLEARANCE', event['certificate']['violations'])

    def test_section_that_math10_refuses_afterwards_is_recorded_as_rejected(self):
        self.resolve(self.chamfer())                        # accepted, but finish() never comes
        record = self.normalizer.to_json()
        self.assertEqual(record['counts'], {'sections': 1, 'sections_rejected': 1})
        [event] = record['events']
        self.assertEqual((event['status'], event['reason']), (pn.REJECTED, 'MATH10_CHECK'))
        self.assertEqual(record['max_deviation_mm'], 0.0)   # nothing was normalized

    def test_recorded_deviation_is_the_distance_to_the_kept_vertex(self):
        normalizer = pn.PerimeterNormalizer()
        fx.offset([fx.material(fx.chamfer(0.5 * TAU))], normalizer=normalizer)
        [event] = normalizer.events
        [merge] = event['merges']
        self.assertAlmostEqual(merge['deviation_mm'], 0.5 * TAU, delta=1e-3 * TAU)
        self.assertEqual((event['deviation_mm'], event['certificate']['deviation_mm'],
                          normalizer.to_json()['max_deviation_mm']),
                         (merge['deviation_mm'],) * 3)


if __name__ == '__main__':
    unittest.main()
