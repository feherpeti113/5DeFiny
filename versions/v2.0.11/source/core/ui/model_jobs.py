"""Background STL and calibration jobs for the Qt application."""
from dataclasses import replace
import hashlib
import threading
from time import perf_counter

from PySide6.QtCore import QObject, Signal, Slot


class ModelJob(QObject):
    succeeded = Signal(object)
    failed = Signal(str)
    finished = Signal()
    progress = Signal(object)

    def __init__(self, operation, payload):
        super().__init__()
        self.operation = operation
        self.payload = payload
        self._cancel = threading.Event()

    def request_cancel(self):
        """Ask a running calibration to stop after the current block (thread-safe)."""
        self._cancel.set()

    @Slot()
    def run(self):
        try:
            if self.operation == 'load':
                from core.mesh_io import load_stl
                value = load_stl(self.payload)
            elif self.operation == 'slice':
                from core.machine.calibration import generate_mesh_raster_segments
                model, scale, params = self.payload
                if scale != 1.0:
                    model = model.copy().apply_scale(scale)
                value = generate_mesh_raster_segments(model, **params)
                if not value:
                    raise ValueError(
                        'Nem keletkezett kontúr. Ellenőrizd az STL geometriáját, '
                        'méretét és a rétegmagasságot.')
                if scale != 1.0:
                    # The viewer and follower already apply the display scale.
                    value = [segment.with_points(
                        replace(point, x=point.x / scale, y=point.y / scale,
                                z=point.z / scale) for point in segment.points)
                        for segment in value]
            elif self.operation == 'calibration':
                value = self._calibrate(*self.payload)
            else:
                raise ValueError(f'Ismeretlen feldolgozási feladat: {self.operation}')
        except Exception as exc:
            self.failed.emit(f'{type(exc).__name__}: {exc}')
        else:
            self.succeeded.emit(value)
        finally:
            self.finished.emit()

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
                self.progress.emit((processed_now, total, persisted))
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
