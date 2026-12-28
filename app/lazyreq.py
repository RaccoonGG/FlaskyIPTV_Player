"""``requests`` without paying for it at start-up.

Importing ``requests`` (with urllib3, charset detection, ...) takes a noticeable part of a second on a normal PC, and
six modules used to do it before the window was drawn. They now use ``LazyRequests`` instead: it behaves like the
module (``requests.get``, ``requests.RequestException``, ``requests.Response``, ...) and loads the real one the first
time something is used, which is on a background thread (first translation, update check, picture download).

The ``import requests`` below is deliberately a plain statement inside the method: the packager finds it by reading
the code, so the library still ends up in the EXE.
"""
from __future__ import annotations

import threading


class LazyRequests:
    def __getattr__(self, name):
        import requests as real
        return getattr(real, name)


class LazySession:
    """A ``requests.Session`` that is created on first use (one per instance; thread-safe)."""

    def __init__(self, headers: dict | None = None):
        self.__dict__["_headers"] = dict(headers or {})
        self.__dict__["_real"] = None
        self.__dict__["_guard"] = threading.Lock()

    def _session(self):
        with self._guard:
            if self._real is None:
                import requests as real
                session = real.Session()
                session.headers.update(self._headers)
                self.__dict__["_real"] = session
            return self._real

    def __getattr__(self, name):
        return getattr(self._session(), name)
