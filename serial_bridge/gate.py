# -*- coding: utf-8 -*-
"""进程内单写者闸门：手动优先、补采让路。"""
import threading

_GATE = None
_GATE_LOCK = threading.Lock()


class _Gate(object):
    def __init__(self):
        self._mutex = threading.Lock()
        self._cond = threading.Condition(self._mutex)
        self._owner = None
        self._manual_waiting = 0

    def acquire(self, priority, timeout=None):
        manual = (priority == 0)
        with self._cond:
            if manual:
                self._manual_waiting += 1
            try:
                while self._owner is not None or (not manual and self._manual_waiting):
                    if not self._cond.wait(timeout):
                        return False
                self._owner = priority
                return True
            finally:
                if manual:
                    self._manual_waiting -= 1
                    self._cond.notify_all()

    def release(self):
        with self._cond:
            self._owner = None
            self._cond.notify_all()


def _get():
    global _GATE
    if _GATE is None:
        with _GATE_LOCK:
            if _GATE is None:
                _GATE = _Gate()
    return _GATE


class priority(object):
    """with priority(0): ...  0=手动，1=补采"""

    def __init__(self, level=1, timeout=10.0):
        self.level = int(level)
        self.timeout = timeout

    def __enter__(self):
        self.acquired = bool(_get().acquire(self.level, self.timeout))
        return self

    def __exit__(self, *exc):
        if getattr(self, "acquired", False):
            _get().release()
        return False
