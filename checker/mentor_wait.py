"""Short-lived notifications for the two @ans callbacks. SQLite owns the replies."""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager

from checker.http_security import peer_closed

MAX_WAIT = 8
_lock = threading.Lock()
_listeners: dict[tuple[str, int], dict[threading.Event, str]] = {}


@contextmanager
def listen(key: tuple[str, int], owner: str, capacity: int):
    """Subscribe before reading status so callbacks cannot race the first read."""
    event = None
    with _lock:
        # Leave space for grading, callbacks and ordinary short polls. One
        # student may be waiting for both a review and a follow-up.
        owners = [user for group in _listeners.values() for user in group.values()]
        if len(owners) < capacity and owners.count(owner) < 2:
            event = threading.Event()
            _listeners.setdefault(key, {})[event] = owner
    try:
        yield event
    finally:
        if event is not None:
            with _lock:
                del _listeners[key][event]
                if not _listeners[key]:
                    del _listeners[key]


def notify(key: tuple[str, int]) -> None:
    with _lock:
        for event in _listeners.get(key, ()):
            event.set()


def wait(event: threading.Event, connection, timeout: float) -> None:
    deadline = time.monotonic() + min(timeout, MAX_WAIT)
    while (left := deadline - time.monotonic()) > 0:
        if event.wait(min(0.5, left)) or peer_closed(connection):
            return
