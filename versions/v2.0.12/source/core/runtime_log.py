"""Small JSON-lines session logger for the desktop slicer.

RUNTIME-LOG-01: ``error`` writes an unexpected error with its traceback, the last user actions and
the state of the program; ``capture_errors`` (the application only) also catches the errors of
every Qt slot and thread, the crash of the interpreter and a previous session that never ended.
A crash writes plain text, so it goes to a file of its own (``slicer_runtime-crash-NNNN.log``, kept
only if it has content); the next session reports it. The log itself stays JSON lines.
"""
from __future__ import annotations

import atexit
import faulthandler
import json
import os
import sys
import threading
import time
import traceback
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

RECENT_ACTIONS = 12         # user actions an error event carries
TRACEBACK_FRAMES = 40       # the innermost ones


def _running(pid):
    """Whether the process still exists (posix only; elsewhere unknown = False)."""
    if os.name != 'posix' or not isinstance(pid, int):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass
    return True


def _parse(line):
    try:
        value = json.loads(line)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


class RuntimeLog:
    """Append one complete application session to a portable log file."""

    def __init__(self, location, prefix='slicer_runtime'):
        location = Path(location)
        self.path = (location if location.suffix.lower() == '.log'
                     else self._next_path(location, prefix))
        self.started_at = datetime.now(timezone.utc)
        self.started_monotonic = time.perf_counter()
        self._stream = None
        self._lock = threading.Lock()
        self._finished = False
        self._recent = deque(maxlen=RECENT_ACTIONS)
        self._error_counts = {}
        self._crash_stream = None
        self.state_source = None    # callable -> dict: what the program is doing (errors)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._stream = self.path.open('a', encoding='utf-8')
            self.event('session_started',
                       started_utc=self.started_at.isoformat(timespec='seconds'),
                       pid=os.getpid())
        except OSError:
            # Logging must never prevent the slicer from starting.
            self._stream = None
        atexit.register(self.finish)

    @staticmethod
    def _next_path(directory, prefix):
        directory.mkdir(parents=True, exist_ok=True)
        numbers = []
        for candidate in directory.glob(f'{prefix}_*.log'):
            suffix = candidate.stem.rsplit('_', 1)[-1]
            if suffix.isdigit():
                numbers.append(int(suffix))
        number = max(numbers, default=0) + 1
        return directory / f'{prefix}_{number:04d}.log'

    def event(self, name, **fields):
        """Write one structured event when the log file is available."""
        payload = {'event': str(name),
                   'timestamp_utc': datetime.now(timezone.utc).isoformat(
                       timespec='seconds')}
        payload.update(fields)
        with self._lock:
            if self._stream is None or self._finished:
                return
            try:
                self._stream.write(json.dumps(payload, ensure_ascii=False,
                                              default=str) + '\n')
                self._stream.flush()
            except OSError:
                self._stream = None

    # -- errors (RUNTIME-LOG-01) ---------------------------------------------------------
    def action(self, text):
        """Remember a user action; only an error event writes it out."""
        self._recent.append(f'{datetime.now():%H:%M:%S} {text}')

    def recent_actions(self):
        return list(self._recent)

    def error(self, error, trace=None, name='application_error'):
        """Log one unexpected error. The same error (type and place) again is only counted:
        one short line for its 10th, 100th, … occurrence, so a timer cannot flood the log."""
        trace = error.__traceback__ if trace is None else trace
        kind = type(error).__name__
        frames = traceback.extract_tb(trace, limit=-TRACEBACK_FRAMES)
        own = [f for f in frames if 'site-packages' not in f.filename] or list(frames)
        where = f'{Path(own[-1].filename).name}:{own[-1].lineno} {own[-1].name}' if own else None
        key = kind, frozenset((f.filename, f.lineno) for f in frames)
        with self._lock:
            count = self._error_counts[key] = self._error_counts.get(key, 0) + 1
        if count == 1:
            self.event(name, message=f'Programhiba: {kind}: {error}', where=where,
                       error_type=kind, error=str(error), recent_actions=self.recent_actions(),
                       state=self._state(), traceback=''.join(traceback.format_exception(
                           type(error), error, trace, limit=-TRACEBACK_FRAMES)).splitlines())
        elif str(count).rstrip('0') == '1':
            self.event(f'{name}_repeated', message=f'Ugyanaz a programhiba {count} alkalommal: '
                       f'{kind}: {error}', where=where, error_type=kind, count=count)

    def _state(self):
        """Only the main thread may look at the widgets."""
        if (self.state_source is None
                or threading.current_thread() is not threading.main_thread()):
            return None
        try:
            return self.state_source()
        except Exception as exc:
            return {'unavailable': f'{type(exc).__name__}: {exc}'}

    def _log_unexpected(self, error, trace):
        if isinstance(error, Exception):        # not Ctrl+C or a wanted exit
            try:
                self.error(error, trace)
            except Exception:                   # reporting never hides the error itself
                pass

    def capture_errors(self):
        """For the application itself (it changes the hooks of the whole process)."""
        self._report_previous_session()
        hook, thread_hook = sys.excepthook, threading.excepthook

        def on_error(kind, error, trace):
            self._log_unexpected(error, trace)
            hook(kind, error, trace)

        def on_thread_error(args):
            self._log_unexpected(args.exc_value, args.exc_traceback)
            thread_hook(args)

        sys.excepthook, threading.excepthook = on_error, on_thread_error
        if self._stream is not None:
            try:
                self._crash_stream = self._crash_path(self.path).open('w', encoding='utf-8')
                faulthandler.enable(self._crash_stream)
            except (OSError, ValueError, RuntimeError):
                self._end_crash_capture()

    def _end_crash_capture(self):
        stream, self._crash_stream = self._crash_stream, None
        if stream is None:
            return
        faulthandler.disable()
        stream.close()
        self._drop_if_empty(self._crash_path(self.path))

    @staticmethod
    def _crash_path(log_path):
        """Beside the log, outside the ``slicer_runtime_*.log`` pattern of its readers."""
        head, _, number = log_path.stem.rpartition('_')
        return log_path.with_name(f'{head or "log"}-crash-{number}{log_path.suffix}')

    @staticmethod
    def _drop_if_empty(path):
        try:
            if path.stat().st_size == 0:
                path.unlink()
        except OSError:
            pass

    def _report_previous_session(self):
        """The log before this one, if its session neither ended in order nor still runs."""
        head, _, number = self.path.stem.rpartition('_')
        if not number.isdigit():
            return
        previous = self.path.with_name(f'{head}_{int(number) - 1:04d}{self.path.suffix}')
        try:
            events = [e for e in map(_parse, previous.read_text(
                encoding='utf-8', errors='replace').splitlines()) if e is not None]
        except OSError:
            return
        if (not events or events[-1].get('event') == 'session_finished'
                or _running(events[0].get('pid'))):
            return
        crash_path = self._crash_path(previous)
        try:
            crash = crash_path.read_text(encoding='utf-8', errors='replace').splitlines()
        except OSError:
            crash = []
        self._drop_if_empty(crash_path)
        windows = [e['event'] for e in events
                   if e.get('event') in ('window_frozen', 'window_recovered')]   # freeze_watch
        self.event('previous_session_unfinished',
                   message=('Az előző futás összeomlott.' if crash else
                            'Az előző futás lefagyott, és nem zárult le rendesen.'
                            if windows[-1:] == ['window_frozen'] else
                            'Az előző futás nem zárult le rendesen (kényszerített kilépés, '
                            'lefagyás vagy a gép leállása).'),
                   log=previous.name, last_event=events[-1], crash=crash[:80] or None)

    def finish(self, reason='application_exit'):
        """Write the final duration once, including interpreter shutdown."""
        with self._lock:
            if self._finished:
                return
            self._finished = True
            self._end_crash_capture()
            if self._stream is None:
                return
            payload = {
                'event': 'session_finished',
                'started_utc': self.started_at.isoformat(timespec='seconds'),
                'timestamp_utc': datetime.now(timezone.utc).isoformat(
                    timespec='seconds'),
                'reason': reason,
                'duration_seconds': round(
                    time.perf_counter() - self.started_monotonic, 6),
            }
            try:
                self._stream.write(json.dumps(payload, ensure_ascii=False) + '\n')
                self._stream.flush()
                self._stream.close()
            except OSError:
                pass
