"""ADAPT-01.6 - lets the one that asked for a section stop it.

``check()`` is called in the loops of the section code. It does nothing unless the thread runs
inside ``checked_by(hook)``; then the hook may raise ``Interrupted``: the section is abandoned,
nothing is returned, nothing is cached. Headless callers and layer sequences have no hook.
"""
import threading
from contextlib import contextmanager

_hooks = threading.local()


class Interrupted(Exception):
    """Stopped on request: neither a section nor a refusal nor an error."""


def check():
    hook = getattr(_hooks, 'hook', None)
    if hook is not None:
        hook()


@contextmanager
def checked_by(hook):
    """``hook`` is called by every ``check`` of this thread until the block ends."""
    before, _hooks.hook = getattr(_hooks, 'hook', None), hook
    try:
        yield
    finally:
        _hooks.hook = before
