"""Finds the two files needed from DJI Assistant 2 for macOS, or takes them out of its installer.

The installer is only read. Nothing in it is run, so this works on every system.
"""

import http.client
import os
import shutil
import struct
import tempfile
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zlib

from . import account, log, login, signing

INSTALLER = (
    "https://terra-1-g.djicdn.com/851d20f7b9f64838a34cd02351370894/Software%20DA%202/"
    "DJI%20Assistant%202(Consumer%20Drones%20Series)%202.1.43.pkg"
)
SERVICE = "DJIService"
FILES = (f"/Contents/MacOS/{SERVICE}", f"/Contents/MacOS/DJIServices/{signing.ACTIVATION_LIBRARY}")
CHUNK = 256 * 1024
MAX_CONTENTS = 4 * 1024 * 1024
MAX_FILE = 64 * 1024 * 1024
TIMEOUT = 30


class AssistantError(Exception):
    pass


def saved_service():
    return os.path.join(account.assistant_folder(), SERVICE)


def find_service(path=None):
    """Return the DJIService to read: the given one, an installed one, or the one saved here."""
    path = signing.service_path(path)
    if path == signing.DEFAULT_SERVICE and not os.path.exists(path) and os.path.exists(saved_service()):
        return saved_service()
    return path


def is_ready(service):
    """Say whether every value the app needs can be read."""
    try:
        signing.read_signing_value(service)
        login.read_login_key(service)
        signing.read_activation_key(service)
    except signing.SigningError:
        return False
    return True


class _Stream:
    """Reads exact amounts from a function that returns the next bytes, or none at the end."""

    def __init__(self, more):
        self._more = more
        self._data = bytearray()

    def _fill(self):
        data = self._more()
        if not data:
            raise AssistantError("the installer ends too early")
        self._data += data

    def read(self, size):
        while len(self._data) < size:
            self._fill()
        data = bytes(self._data[:size])
        del self._data[:size]
        return data

    def skip(self, size):
        while len(self._data) < size:
            size -= len(self._data)
            self._data.clear()
            self._fill()
        del self._data[:size]

    def some(self):
        if not self._data:
            self._fill()
        data = bytes(self._data)
        self._data.clear()
        return data


def _open_payload(package):
    """Go to the files in a macOS installer, a xar archive, and return them unpacked."""
    header = package.read(28)
    magic, header_size, _, packed, unpacked, _ = struct.unpack(">4sHHQQI", header)
    if magic != b"xar!" or header_size < 28 or max(packed, unpacked) > MAX_CONTENTS:
        raise AssistantError("this is not the macOS installer of DJI Assistant 2 (Consumer Drones Series)")
    package.skip(header_size - 28)
    try:
        contents = zlib.decompressobj().decompress(package.read(packed), MAX_CONTENTS)
        if b"<!DOCTYPE" in contents or b"<!ENTITY" in contents:
            raise ValueError
        payload = next(f for f in ET.fromstring(contents).iter("file") if f.findtext("name") == "Payload")
        offset = int(payload.findtext("data/offset"))
    except (zlib.error, ET.ParseError, StopIteration, TypeError, ValueError):
        raise AssistantError("the contents of the installer cannot be read") from None
    if offset < 0:
        raise AssistantError("the contents of the installer cannot be read")
    package.skip(offset)

    unpacker = zlib.decompressobj(31)

    def more():
        while not unpacker.eof:
            data = unpacker.decompress(unpacker.unconsumed_tail or package.some(), CHUNK)
            if data:
                return data
        return b""

    return _Stream(more)


def read_installer(more):
    """Return the needed files from an installer. more() returns its next bytes. Stops once it has all."""
    found = {}
    try:
        payload = _open_payload(_Stream(more))
        while len(found) < len(FILES):
            # The files are in the old cpio format with octal numbers.
            header = payload.read(76)
            if header[:6] != b"070707":
                raise AssistantError("the files in the installer have an unknown layout")
            name_size, size = int(header[59:65], 8), int(header[65:76], 8)
            name = payload.read(name_size).rstrip(b"\0").decode("utf-8", "replace")
            if name == "TRAILER!!!":
                raise AssistantError("the installer does not have the needed files")
            wanted = next((file for file in FILES if name.endswith(file)), None)
            if wanted is None:
                payload.skip(size)
            elif size > MAX_FILE:
                raise AssistantError("a file in the installer is too large")
            else:
                found[os.path.basename(wanted)] = payload.read(size)
    except (zlib.error, ValueError):
        raise AssistantError("the installer is damaged") from None
    return found


def save(files):
    """Check and keep the files, then return the path of DJIService."""
    folder = account.assistant_folder()
    os.makedirs(os.path.dirname(folder), mode=0o700, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(folder)) as draft:
        for name, data in files.items():
            with open(os.path.join(draft, name), "wb") as f:
                f.write(data)
        if not is_ready(os.path.join(draft, SERVICE)):
            raise AssistantError("this version of DJI Assistant 2 is not supported, 2.1.43 is needed")
        os.makedirs(folder, mode=0o700, exist_ok=True)
        for name in files:
            shutil.move(os.path.join(draft, name), os.path.join(folder, name))
    return saved_service()


def download(progress=lambda size: None):
    """Get the files from DJI's installer. progress gets the size so far and can raise to stop."""
    log.add("web", f"GET {INSTALLER}")
    size = 0

    def more():
        nonlocal size
        data = response.read(CHUNK)
        size += len(data)
        progress(size)
        return data

    try:
        with urllib.request.urlopen(INSTALLER, timeout=TIMEOUT) as response:
            return save(read_installer(more))
    except urllib.error.HTTPError as e:
        e.close()
        raise AssistantError(f"DJI's server returned HTTP {e.code}") from None
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError) as e:
        raise AssistantError(f"cannot reach DJI's server: {e}") from None
