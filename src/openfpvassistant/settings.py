"""Keeps the choices from the settings page."""

import json
import threading

from . import log
from .account import write_private


class Settings:
    """Keeps the choices only until the app is closed without a path."""

    def __init__(self, path=None, beta=False):
        self._path = path
        self._lock = threading.Lock()
        self._values = {"updates": True, "beta": beta, "skipped": None}
        for name, value in self._load().items():
            if name in ("updates", "beta") and isinstance(value, bool) or name == "skipped" and isinstance(value, str):
                self._values[name] = value

    def get(self):
        with self._lock:
            return dict(self._values)

    def set(self, name, value):
        with self._lock:
            self._values[name] = value
            if self._path:
                try:
                    write_private(self._path, json.dumps(self._values).encode())
                except OSError as e:
                    log.add("error", f"cannot save the settings: {e}")

    def _load(self):
        try:
            with open(self._path or "", encoding="utf-8") as f:
                values = json.load(f)
        except (OSError, ValueError):
            return {}
        return values if isinstance(values, dict) else {}
