"""Layer generation in the background: slicing, the check of the layers, their section validity.

A ``LayerJob`` runs in a ``model_jobs.ModelJobThread`` (see there who owns what). It has no
signals: a timer of the panel looks at it, and takes the result once it has ``ended``. Until then
the sequence belongs to the job; the panel only asks how many layers it has.
"""
import threading
import traceback
from time import perf_counter

from PySide6.QtCore import QObject

from core.ui.model_jobs import JobCancelled


class LayerJob(QObject):
    def __init__(self, builder, section_validator=None):
        super().__init__()
        self.builder = builder
        self._validator = section_validator
        self.checked = None                 # share of the check that is done; None = slicing
        self.validity = None                # gi.apply_to_layer_sequence, if there is a validator
        self.check_seconds = 0.0
        self.error = None                   # 'Type: text' of a failure
        self.error_traceback = None
        self._dropped, self._ended = threading.Event(), threading.Event()

    @property
    def ended(self):
        return self._ended.is_set()

    def request_cancel(self):
        """Nobody wants the result any more: stop after the current layer or step."""
        self._dropped.set()
        self.builder.cancel()

    def run(self):
        """Runs in the worker thread."""
        try:
            while self.builder.step(1):
                pass
            self.check()
        except JobCancelled:
            pass
        except BaseException as exc:        # nothing may leave the thread unreported
            self.error = f'{type(exc).__name__}: {exc}'
            self.error_traceback = traceback.format_exc(limit=-40).splitlines()
        finally:
            self._ended.set()

    def check(self):
        """Validate the layers there are and judge their sections."""
        started = perf_counter()
        self._show(0, 1)
        sequence = self.builder.finish(on_progress=self._show)
        if self._validator is not None:      # GEOMETRY-INTEGRATION-01
            from core.slicing import geometry_integration as gi
            self.validity = gi.apply_to_layer_sequence(
                sequence, _Watched(self._validator, self._show, len(sequence)), self.builder.md)
        self.check_seconds = perf_counter() - started

    def _show(self, done, total):
        if self._dropped.is_set():
            raise JobCancelled
        self.checked = done / max(total, 1)


class _Watched:
    """A section validator that reports how far it is."""

    def __init__(self, validator, show, total):
        self.mode, self.policy = validator.mode, getattr(validator, 'policy', None)
        self._validator, self._show = validator, show
        self._done, self._total = 0, total

    def record(self, mesh_data, result):
        self._show(self._done, self._total)
        self._done += 1
        return self._validator.record(mesh_data, result)
