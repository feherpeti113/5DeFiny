"""Background STL loading and slicing jobs for the Qt application."""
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
                from core.slicer import generate_planar_segments
                model, params = self.payload
                value = generate_planar_segments(model, **params)
                if not value:
                    raise ValueError(
                        'Nem keletkezett kontúr. Ellenőrizd az STL geometriáját, '
                        'méretét és a rétegmagasságot.')
            else:
                raise ValueError(f'Ismeretlen feldolgozási feladat: {self.operation}')
        except Exception as exc:
            self.failed.emit(f'{type(exc).__name__}: {exc}')
        else:
            self.succeeded.emit(value)
        finally:
            self.finished.emit()
