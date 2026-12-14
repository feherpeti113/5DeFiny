"""Background STL loading and slicing jobs for the Qt application."""
from dataclasses import replace

from PySide6.QtCore import QObject, Signal, Slot


class ModelJob(QObject):
    succeeded = Signal(object)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, operation, payload):
        super().__init__()
        self.operation = operation
        self.payload = payload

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
            else:
                raise ValueError(f'Ismeretlen feldolgozási feladat: {self.operation}')
        except Exception as exc:
            self.failed.emit(f'{type(exc).__name__}: {exc}')
        else:
            self.succeeded.emit(value)
        finally:
            self.finished.emit()
