"""Keeps DJI's version lists and configs, so the app window asks DJI only when needed."""

import contextlib
import json
import os
import threading
import time
from dataclasses import asdict

from . import firmware, log
from .account import write_private

# How long a version list is used before DJI is asked again, in seconds. Configs of released versions are kept.
LIST_AGE = 6 * 3600


class Cache:
    """Keeps nothing without a folder. Requests wait for each other, so two for the same thing ask DJI once."""

    def __init__(self, folder=None):
        self._folder = folder
        self._lock = threading.Lock()

    def releases(self, product, signing_value, again=False):
        """Return DJI's version list and when it was read. again asks DJI in any case, also for the configs."""
        firmware.check_product(product)
        with self._lock:
            if not again and (known := self._load_releases(product)):
                return known
            releases, checked = firmware.fetch_releases(product, signing_value), int(time.time())
            if again:
                self._forget_configs(product)
            values = {"checked": checked, "releases": [asdict(r) for r in releases]}
            self._save(self._path(product, "list.json"), json.dumps(values).encode())
            return releases, checked

    def config(self, product, version, signing_value):
        firmware.check_product(product)
        path = self._path(product, f"{firmware.check_version(version)}.cfg.sig")
        with self._lock:
            if known := self._load_config(path, version):
                return known
            raw, config = firmware.fetch_config(product, version, signing_value)
            self._save(path, raw)
            return config

    def _files(self):
        """Return the paths of everything kept here."""
        found = []
        with contextlib.suppress(OSError):
            for product in os.listdir(self._folder or ""):
                folder = os.path.join(self._folder, product)
                if not os.path.islink(folder) and os.path.isdir(folder):
                    names = [n for n in os.listdir(folder) if n == "list.json" or n.endswith(".cfg.sig")]
                    found += [os.path.join(folder, name) for name in names]
        return found

    def size(self):
        return files_size(self._files())

    def clear(self):
        with self._lock:
            for path in self._files():
                os.remove(path)

    def _path(self, product, name):
        return os.path.join(self._folder, product, name) if self._folder else None

    def _load_releases(self, product):
        try:
            values = json.loads(_read(self._path(product, "list.json")))
            checked = values["checked"]
            # A time in the future comes from a clock that was wrong.
            if 0 <= time.time() - checked < LIST_AGE:
                return [firmware.Release(**item) for item in values["releases"]], checked
        except (OSError, ValueError, TypeError, KeyError):
            pass
        return None

    def _load_config(self, path, version):
        try:
            config = firmware.parse_config(_read(path))
        except (OSError, firmware.FirmwareError):
            return None
        return config if config.version == version else None

    def _forget_configs(self, product):
        if not self._folder:
            return
        folder = os.path.join(self._folder, product)
        try:
            for name in os.listdir(folder):
                if name.endswith(".cfg.sig"):
                    os.remove(os.path.join(folder, name))
        except FileNotFoundError:
            pass
        except OSError as e:
            log.add("error", f"cannot clear the cache: {e}")

    def _save(self, path, data):
        if path:
            try:
                write_private(path, data)
            except OSError as e:
                log.add("error", f"cannot save to the cache: {e}")


def files_size(paths):
    """Return the bytes of these files together. Missing ones count as nothing."""
    size = 0
    for path in paths:
        with contextlib.suppress(OSError):
            size += os.path.getsize(path)
    return size


def _read(path):
    if path is None:
        raise FileNotFoundError
    with open(path, "rb") as f:
        return f.read(firmware.MAX_REPLY)
