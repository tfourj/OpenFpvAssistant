"""Keeps the choices from the settings page."""

import json
import threading

from . import log, outgoing
from .account import write_private


DRIVERS = ("auto", "winusb", "dji")
# How many versions are downloaded at once.
MAX_DOWNLOADS = 4
CHECKS = {"user_agent": outgoing.check_user_agent, "proxy": outgoing.check_proxy}


def _is_checked(check, value):
    try:
        return isinstance(value, str) and check(value) == value
    except outgoing.RequestError:
        return False


def _is_valid(name, value):
    if name == "driver":
        return value in DRIVERS
    if name == "downloads":
        return type(value) is int and 1 <= value <= MAX_DOWNLOADS
    if name in CHECKS:
        return value is None or _is_checked(CHECKS[name], value)
    return type(value) is (str if name == "skipped" else bool)


class Settings:
    """Keeps the choices only until the app is closed without a path."""

    def __init__(self, path=None, beta=False):
        self._path = path
        self._lock = threading.Lock()
        self._values = {
            "find": True, "choose": False, "updates": True, "beta": beta, "skipped": None, "driver": "auto",
            "downloads": 2,
        }
        # A demo has no path, but its requests use what was chosen before.
        self._values |= outgoing.chosen()
        for name, value in self._load().items():
            if name in self._values and _is_valid(name, value):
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
