"""ADAPT-01.6: the section of one reference plane in the background.

A ``SectionJob`` runs in a ``model_jobs.ModelJobThread`` (see there who owns what). The thread
only waits: the section is computed by ``section_worker.SectionWorker`` in its own process. The
job never touches a widget. The preview starts one job at a time and takes the outcome when the
thread has finished, if it is still the one it waits for.
"""
import threading
import traceback
from time import perf_counter

from PySide6.QtCore import QObject

from core.slicing import geometry_integration as gi
from core.slicing import interrupt


class SectionJob(QObject):
    def __init__(self, request, generation, worker, cache):
        super().__init__()
        self.request = request              # immutable, like its mesh
        self.generation = generation        # of the preview; only the GUI thread uses it
        self.outcome = None
        self.error = None                   # 'Type: text' of a failure
        self.error_traceback = None
        self.seconds = 0.0
        self._worker, self._cache = worker, cache
        self._dropped = threading.Event()

    def request_cancel(self):
        """Nobody wants the result any more: stop at the next check."""
        self._dropped.set()

    @property
    def cancel_requested(self):
        return self._dropped.is_set()

    def run(self):
        """Runs in the worker thread."""
        started = perf_counter()
        try:
            outcome = self._worker.compute(self.request, self._dropped)
            if outcome.validity['verdict'] == gi.REJECTED:      # as ``SectionService`` keeps them
                self._cache.put(self.request.key, outcome)
            self.outcome = outcome
        except interrupt.Interrupted:
            pass
        except BaseException as exc:        # nothing may leave the thread unreported
            trace = getattr(exc, 'trace', None)
            self.error = str(exc) if trace else f'{type(exc).__name__}: {exc}'
            self.error_traceback = trace or traceback.format_exc(limit=-40).splitlines()
        finally:
            self.seconds = perf_counter() - started
