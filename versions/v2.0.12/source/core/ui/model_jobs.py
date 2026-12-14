"""Background STL and calibration jobs for the Qt application.

Ownership (GEOMETRY-CLOSEOUT-02). A ``ModelJob`` and its ``ModelJobThread`` belong to the GUI
thread from creation to destruction; only ``ModelJob.run`` executes in the other thread, and that
thread has no event loop. So no QObject is ever destroyed there. (Before, the worker lived in the
other thread and destroyed itself there: ``~QObject`` held a Qt connection mutex and waited for
the GIL, while the GUI thread held the GIL in ``connect`` and waited for that mutex.)

* results reach the GUI through queued connections; every signal names its job, so the receiver
  can drop a result it no longer wants;
* ``_LIVE`` keeps every started thread until ``reap`` has joined it: no window and no dropped
  reference can destroy a running ``QThread``, and the last reference is never the worker's;
* ``request_cancel`` is cooperative. A load that does not stop in time is abandoned by its window
  (it only reads); ``shutdown`` bounds the wait at the end of the application. No thread is ever
  terminated.
"""
import hashlib
import threading
import traceback
from time import monotonic, perf_counter

from PySide6.QtCore import QObject, QThread, Signal, Slot

from core.ui import model_log

JOIN_LIMIT_MS = 5000        # a thread that announced its end, until it has really ended
SHUTDOWN_LIMIT_S = 5.0      # end of the application: all jobs together
_LIVE = set()               # started and not yet joined (GUI thread only)


class JobCancelled(Exception):
    """The load stopped on request: neither a result nor an error."""


class ModelJob(QObject):
    """One background operation. Every signal carries the job itself first."""

    succeeded = Signal(object, object)
    failed = Signal(object, str)
    progress = Signal(object, object)

    def __init__(self, operation, payload, geometry_mode=None):
        super().__init__()
        self.operation = operation
        self.payload = payload
        # GEOMETRY-INTEGRATION-01: None / 'legacy' = the unchanged load (the bare mesh is
        # emitted); 'normalized' / 'robust' emit a geometry_integration.GeometryPreparation.
        self.geometry_mode = geometry_mode
        self.rejection = None       # GEOMETRY-CLOSEOUT-01: gi.rejection of a refused model
        self.error_category = None  # core.model_errors category of the failure
        self.error_traceback = None # RUNTIME-LOG-01: its lines
        self.load_seconds = {}      # RUNTIME-LOG-01: reading and preparation of an STL
        self.file_facts = {}
        self.slicing_mesh = None    # of a loaded STL, for ReferencePlanePreview.use_prepared
        self._cancel = threading.Event()

    def request_cancel(self):
        """Ask the job to stop (thread-safe): a calibration after the current block, a load
        after the current step (reading, preparation)."""
        self._cancel.set()

    @property
    def cancel_requested(self):
        return self._cancel.is_set()

    @Slot()
    def run(self):
        """Runs in the worker thread; emits at most one of ``succeeded`` and ``failed``."""
        try:
            if self.operation == 'load':
                value = self._load()
            elif self.operation == 'calibration':
                value = self._calibrate(*self.payload)
            else:
                raise ValueError(f'Ismeretlen feldolgozási feladat: {self.operation}')
        except JobCancelled:
            return
        except BaseException as exc:    # nothing may leave the thread unreported
            try:
                self.error_traceback = traceback.format_exc(limit=-40).splitlines()
                self._classify(exc)
            finally:                    # whatever happens, the GUI hears of the failure
                self.failed.emit(self, f'{type(exc).__name__}: {exc}')
        else:
            self.succeeded.emit(self, value)

    def _load(self):
        from core.mesh_io import load_stl
        self._stop_if_cancelled()
        started = perf_counter()
        value = load_stl(self.payload)
        self.load_seconds['read_seconds'] = round(perf_counter() - started, 3)
        self._stop_if_cancelled()
        self.file_facts = model_log.file_facts(self.payload)
        if self.geometry_mode not in (None, 'legacy'):
            from core.slicing import geometry_integration as gi
            started = perf_counter()
            value = gi.prepare(value, self.geometry_mode, source=gi.file_source(self.payload))
            self.load_seconds['prepare_seconds'] = round(perf_counter() - started, 3)
            self._stop_if_cancelled()
        self._prepare_slicing(value.mesh if hasattr(value, 'record') else value)
        self._stop_if_cancelled()
        return value

    def _prepare_slicing(self, mesh):
        """What the slicing views need of the model."""
        from core.mesh_identity import representation_sha256
        from core.slicing.reference_plane_slicing import prepare_mesh
        started = perf_counter()
        try:
            prepared = prepare_mesh(mesh)
            prepared.representation_sha256      # kept there
            self.slicing_mesh = (representation_sha256(mesh), prepared)
        except Exception:                       # the views do it themselves and report it
            self.slicing_mesh = None
        self.load_seconds['mesh_seconds'] = round(perf_counter() - started, 3)

    def _stop_if_cancelled(self):
        if self._cancel.is_set():
            raise JobCancelled

    def _classify(self, error):
        """GEOMETRY-CLOSEOUT-02: expected refusal or unexpected error; only a typed geometry
        refusal of a validated mode leaves a ``rejection`` (possible knowledge)."""
        from core import model_errors
        self.error_category = model_errors.category(error)
        if (self.operation == 'load' and self.geometry_mode not in (None, 'legacy')
                and self.error_category == model_errors.GEOMETRY):
            from core.slicing import geometry_integration as gi
            self.rejection = gi.rejection(self.payload, self.geometry_mode, error)

    def _calibrate(self, mesh, machine, settings, recording=None):
        """Fast cube sweep; with ``recording`` every sample is also stored.

        ``recording`` = {'database', 'log_dir', 'software_version'}. The
        recorder (and its SQLite connection) is created in this worker
        thread. A storage failure raises, so it can never look like a
        successful calibration; the message keeps the processed / stored
        counts and the detailed log path.
        """
        from core.machine.calibration import generate_calibration_path
        from core.machine.calibration_sweep import run_calibration_sweep

        started = perf_counter()
        path = generate_calibration_path(mesh, **settings)
        total = len(path.targets)
        recorder = None
        if recording is not None:
            from core.learning.adapters import FastCubeRecorder
            recorder = FastCubeRecorder(
                recording['database'], recording['log_dir'], machine=machine, path=path,
                settings=settings, software_version=recording.get('software_version'),
                stl_id='calibration_cube', model_version=_mesh_version(mesh))
            recorder.open()
        last_update = started
        processed_now = 0

        def emit(force=False):
            nonlocal last_update
            now = perf_counter()
            if force or now - last_update >= 0.2:
                persisted = recorder.persisted if recorder is not None else None
                self.progress.emit(self, (processed_now, total, persisted))
                last_update = now

        def report(processed, total_samples):
            nonlocal processed_now
            processed_now = processed
            emit(processed == total_samples)

        if recorder is not None:
            recorder.heartbeat = emit
        try:
            result = run_calibration_sweep(path, machine, progress=report,
                                           sample_sink=recorder,
                                           should_stop=self._cancel.is_set)
        except Exception as exc:
            if recorder is None:
                raise
            summary = recorder.fail(exc)
            raise RuntimeError(
                f'{type(exc).__name__}: {exc} | {_persistence_text(summary)}') from exc
        result = dict(result, settings=settings)
        if recorder is not None:
            processed_now = result['processed_points']
            result['persistence'] = recorder.finish(result)
            emit(True)
        result['elapsed_seconds'] = round(perf_counter() - started, 3)
        return result


# As much as Python gives its own threads. Qt's 512 KB on macOS is less than one call of
# numpy.linalg.solve takes (OpenBLAS: 543 KB): the program crashed in the check of S2 layers.
STACK_BYTES = 16 * 1024 * 1024


class ModelJobThread(QThread):
    """Runs one ``ModelJob``. No parent and no event loop; only ``reap`` lets go of it."""

    def __init__(self, job):
        super().__init__()
        self.setStackSize(STACK_BYTES)
        self.job = job

    def launch(self):
        reap()
        _LIVE.add(self)
        self.start()

    def run(self):
        self.job.run()


def is_live(thread):
    """Started and not yet joined."""
    return thread in _LIVE


def reap():
    """GUI thread: join the threads that have ended and hand them and their jobs to Qt for
    destruction in this (the owning) thread."""
    for thread in [t for t in _LIVE if t.isFinished()]:
        if thread.wait(JOIN_LIMIT_MS):
            _LIVE.discard(thread)
            thread.job.deleteLater()
            thread.deleteLater()


def shutdown(limit_s=SHUTDOWN_LIMIT_S):
    """GUI thread, after the event loop: ask every job to stop and wait, at most ``limit_s`` in
    all. True if none is left running."""
    deadline = monotonic() + limit_s
    for thread in _LIVE:
        thread.job.request_cancel()
    for thread in list(_LIVE):
        left_ms = int(1000 * (deadline - monotonic()))
        if left_ms > 0:                 # Qt warns about wait(0) on a running thread
            thread.wait(left_ms)
    reap()
    return not _LIVE


def _mesh_version(mesh):
    """Content hash of the calibration mesh (model version of the samples)."""
    try:
        digest = hashlib.sha256(mesh.vertices.tobytes() + mesh.faces.tobytes())
    except AttributeError:
        return None
    return 'sha256:' + digest.hexdigest()[:16]


def _persistence_text(summary):
    return (f'Feldolgozott minta: {summary["processed_samples"]:,}/'
            f'{summary["planned_samples"]:,} · tartósan mentve: '
            f'{summary["persisted_samples"]:,} · állapot: {summary["state"]} · '
            f'részletes napló: {summary["detail_log"]}')
