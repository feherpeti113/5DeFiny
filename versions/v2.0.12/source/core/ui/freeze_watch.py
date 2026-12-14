"""RUNTIME-LOG-02: tells the runtime log when the window stops answering.

A daemon thread sends the GUI thread a queued signal four times a second. If the answer takes
longer than ``FREEZE_LIMIT_S``, the log gets ``window_frozen`` at once (so a freeze that only a
forced exit ends is in the log too) with the place where the program is, and
``window_recovered`` with the whole duration when the answer arrives.

* A native or Qt dialog answers (it runs the event loop), so it is not a freeze; neither is a
  sleeping computer (the monotonic clock stops) or a timer delayed by the system (App Nap):
  queued signals are not timers.
* A computation that never lets go of the interpreter (GIL) stops this thread as well. It is
  recognised afterwards: the thread woke up too late although the process was busy meanwhile.
"""
import sys
import threading
import traceback
from pathlib import Path
from time import monotonic, process_time

from PySide6.QtCore import QObject, Qt, Signal, Slot

FREEZE_LIMIT_S = 2.0
PING_INTERVAL_S = 0.25
BUSY_SHARE = 0.1                        # processor time of a computation / its duration: low,
                                        # other programs may be busy too; asleep it is about 0
STACK_FRAMES = 15                       # the innermost ones
_PROJECT_ROOT = str(Path(__file__).resolve().parents[5])


def _stack(frame):
    """(filename, 'file.py:12 function') of every call, the innermost last. Without source
    text: the files may have changed since the start."""
    frames = traceback.StackSummary.extract(traceback.walk_stack(frame), lookup_lines=False)
    return [(f.filename, f'{Path(f.filename).name}:{f.lineno} {f.name}')
            for f in reversed(frames)]


def _own_place(stack):
    """The innermost call in the program's own code, or None."""
    return next((text for name, text in reversed(stack)
                 if name.startswith(_PROJECT_ROOT) and 'site-packages' not in name), None)


class FreezeWatch(QObject):
    """Create and start it in the GUI thread just before the event loop; stop it after."""

    _ping = Signal()

    def __init__(self, runtime_log, limit_s=FREEZE_LIMIT_S, interval_s=PING_INTERVAL_S):
        super().__init__()
        self._log = runtime_log
        self._limit, self._interval = limit_s, interval_s
        self._gui_thread = threading.get_ident()
        self._answered, self._stopped = threading.Event(), threading.Event()
        self._ping.connect(self._answer, Qt.QueuedConnection)
        self._thread = threading.Thread(target=self._watch, name='freeze-watch', daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self._stopped.set()
        self._answered.set()            # in this order: _watch looks at _stopped after clear()
        self._thread.join(1.0)

    @Slot()
    def _answer(self):
        self._answered.set()

    def _held(self, since, cpu):
        """The interpreter was kept from this thread, too, for longer than the limit."""
        late = monotonic() - since - self._interval
        return late > self._limit and process_time() - cpu > BUSY_SHARE * late

    def _watch(self):
        since, cpu = monotonic(), process_time()
        while not self._stopped.wait(self._interval):
            asked = monotonic()
            held = self._held(since, cpu)
            self._answered.clear()
            if self._stopped.is_set():
                return
            self._ping.emit()
            answered = not held and self._answered.wait(self._limit)
            if self._stopped.is_set():
                return
            if self._held(since, cpu):          # before the question or before the answer
                asked, answered = since + self._interval, False
            if not answered:
                places = self._report_frozen(monotonic() - asked)
                self._answered.wait()                   # the end of the freeze, or stop()
                if self._stopped.is_set():
                    return
                seconds = monotonic() - asked
                self._log.event('window_recovered', message=f'Az ablak {seconds:.1f} s-ig nem '
                                f'válaszolt; itt tartott: {places}', seconds=round(seconds, 1))
            since, cpu = monotonic(), process_time()

    def _report_frozen(self, seconds):
        frames = sys._current_frames()
        stack = _stack(frames.get(self._gui_thread))
        others = [_own_place(_stack(frame)) for ident, frame in frames.items()
                  if ident not in (self._gui_thread, threading.get_ident())]
        others = [place for place in others if place]
        places = '; háttérben: '.join(
            [_own_place(stack) or (stack[-1][1] if stack else 'ismeretlen'), *others])
        self._log.event('window_frozen', message=f'Az ablak nem válaszol (eddig {seconds:.1f} s);'
                        f' itt tart: {places}', seconds=round(seconds, 1),
                        stack=[text for _, text in stack[-STACK_FRAMES:]], background=others,
                        recent_actions=self._log.recent_actions())
        return places
