"""Small JSON-lines session logger for the desktop slicer."""
from __future__ import annotations

import atexit
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path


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
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._stream = self.path.open('a', encoding='utf-8')
            self.event('session_started',
                       started_utc=self.started_at.isoformat(timespec='seconds'))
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
                self._stream.write(json.dumps(payload, ensure_ascii=False) + '\n')
                self._stream.flush()
            except OSError:
                self._stream = None

    def finish(self, reason='application_exit'):
        """Write the final duration once, including interpreter shutdown."""
        with self._lock:
            if self._finished:
                return
            self._finished = True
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
