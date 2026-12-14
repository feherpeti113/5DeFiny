"""ADAPT-01.6 - sections computed in another process, for a program that must stay responsive.

A background thread is not enough: the section code is Python, so it shares one interpreter lock
with the drawing. Measured on the Eiffel tower: one 3D drawing 290 ms alone, 630 ms (worst 2.5 s)
beside a section in a thread, and the section itself took twice as long.

``SectionWorker`` (the asking side) starts one process when it is first needed and keeps it; the
process keeps the last mesh, so only the first section of a model sends it. ``compute`` blocks:
call it from a thread. Nothing but ``kill`` may be called from another thread meanwhile.

Messages, pickled over a socket pair that only the two processes have:
    ('mesh', sha256, MeshData)                 no answer
    ('section', number, sha256, request)       ('outcome' | 'stopped' | 'error', number, ...)
    ('stop', number)                           the section stops at its next ``interrupt.check``
The process ends when the other side is gone, whatever it is doing. No Qt, no files, no store.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import traceback
from dataclasses import dataclass, field
from multiprocessing import Pipe
from multiprocessing.connection import Connection
from pathlib import Path

from . import interrupt
from . import reference_plane_slicing as rps
from . import section_service as ss

SOURCE_ROOT = Path(__file__).resolve().parents[2]
POLL_S = 0.02                       # how often a waiting ``compute`` looks whether to stop


class SectionWorkerError(RuntimeError):
    """The process failed or ended; ``trace``: the lines of its traceback, if there is one."""

    def __init__(self, text, trace=None):
        super().__init__(text)
        self.trace = trace


@dataclass(frozen=True)
class SectionRequest:
    """Everything that defines the section at one exact plane, and its complete ``key``."""
    mesh_data: rps.MeshData = field(repr=False)
    plane: rps.ReferencePlane
    mode: str
    policy: object
    corrections: object
    max_tilt_deg: float
    key: str = field(init=False)

    def __post_init__(self):
        object.__setattr__(self, 'key', ss.section_key(
            self.mesh_data.representation_sha256, self.plane, None, mode=self.mode,
            policy=self.policy, corrections=self.corrections, max_tilt_deg=self.max_tilt_deg))

    def service(self, cache=None):
        return ss.SectionService(self.mesh_data, mode=self.mode, policy=self.policy,
                                 corrections=self.corrections, max_tilt_deg=self.max_tilt_deg,
                                 cache=cache)

    def compute(self, cache=None):
        """The outcome, in this thread."""
        return self.service(cache).section(self.plane)


# ------------------------------------------------------------------ the asking side
class SectionWorker:
    def __init__(self):
        self._process = self._connection = None
        self._mesh = None                    # representation SHA-256 of the mesh it has
        self._number = 0
        self.started = 0                     # processes, for tests and measurements

    @property
    def pid(self):
        return None if self._process is None else self._process.pid

    def compute(self, request, dropped):
        """The ``SectionOutcome`` of ``request``. Raises ``interrupt.Interrupted`` soon after the
        event ``dropped`` is set, ``SectionWorkerError`` if the computation or the process
        failed; the next call then starts a new process if need be."""
        if dropped.is_set():
            raise interrupt.Interrupted
        try:
            self._ensure()
            self._number += 1
            number, sha = self._number, request.mesh_data.representation_sha256
            if self._mesh != sha:
                self._connection.send(('mesh', sha, request.mesh_data))
                self._mesh = sha
            self._connection.send(('section', number, sha, request.plane, request.mode,
                                   request.policy, request.corrections, request.max_tilt_deg))
            asked_to_stop = False
            while not self._connection.poll(POLL_S):
                if dropped.is_set() and not asked_to_stop:
                    self._connection.send(('stop', number))
                    asked_to_stop = True
            kind, answered, *values = self._connection.recv()
        except (EOFError, OSError) as exc:
            code = self._forget()
            if dropped.is_set():
                raise interrupt.Interrupted from None
            raise SectionWorkerError(
                f'a metszetszámító folyamat leállt (kilépési kód: {code})') from exc
        if answered != number:
            self.kill()
            raise SectionWorkerError('a metszetszámító folyamat más kérésre válaszolt')
        if kind == 'error':
            raise SectionWorkerError(*values)
        if kind == 'stopped' or dropped.is_set():
            raise interrupt.Interrupted
        return values[0]

    def _ensure(self):
        if self._process is not None and self._process.poll() is None:
            return
        self._forget()
        mine, its = Pipe()
        try:
            env = {**os.environ, 'PYTHONPATH': os.pathsep.join(
                [str(SOURCE_ROOT), *filter(None, [os.environ.get('PYTHONPATH')])])}
            self._process = subprocess.Popen(
                [sys.executable, *(['-B'] if sys.dont_write_bytecode else []), '-c',
                 'from core.slicing import section_worker as w; w.serve()', str(its.fileno())],
                pass_fds=(its.fileno(),), stdin=subprocess.DEVNULL, env=env)
        finally:
            its.close()
        self._connection, self._mesh = mine, None
        self.started += 1

    def _forget(self):
        """Let go of a process that has ended (or is ending); its exit code."""
        process, self._process = self._process, None
        connection, self._connection, self._mesh = self._connection, None, None
        if connection is not None:
            connection.close()
        if process is None:
            return None
        try:
            return process.wait(1.0)
        except subprocess.TimeoutExpired:
            process.kill()
            return process.wait()

    def kill(self):
        """End the process now (any thread). A waiting ``compute`` sees that it is gone."""
        process = self._process
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()                   # a killed process is gone within milliseconds

    def __del__(self):
        try:
            self.kill()
        except Exception:                    # the interpreter is closing
            pass


# ------------------------------------------------------------------ the process
def serve():
    """Main of the process: the reading thread takes the messages, this one computes."""
    connection = Connection(int(sys.argv[1]))
    tasks, arrived, stopped = [], threading.Condition(), set()

    def read():
        try:
            while True:
                message = connection.recv()
                if message[0] == 'stop':
                    stopped.add(message[1])
                    continue
                with arrived:
                    tasks.append(message)
                    arrived.notify()
        except (EOFError, OSError):
            os._exit(0)                      # nobody is left to answer to
    threading.Thread(target=read, daemon=True).start()

    mesh = None, None
    while True:
        with arrived:
            while not tasks:
                arrived.wait()
            kind, *values = tasks.pop(0)
        if kind == 'mesh':
            mesh = tuple(values)
            continue
        number, sha, plane, *rules = values

        def check(number=number):
            if number in stopped:
                raise interrupt.Interrupted
        try:
            if mesh[0] != sha:
                raise RuntimeError('the mesh of the request has not arrived')
            with interrupt.checked_by(check):
                check()
                answer = 'outcome', number, SectionRequest(mesh[1], plane, *rules).compute()
        except interrupt.Interrupted:
            answer = 'stopped', number
        except Exception as exc:
            answer = ('error', number, f'{type(exc).__name__}: {exc}',
                      traceback.format_exc(limit=-40).splitlines())
        stopped.discard(number)
        connection.send(answer)
