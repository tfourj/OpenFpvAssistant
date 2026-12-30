"""What the app did lately, for the Logs view and a file that outlives a crash. It holds no private values."""

import contextlib
import os
import threading
import time
from collections import deque

KEPT = 2000
MAX_TEXT = 2000
# A full file replaces the older one, so both together stay below twice this.
MAX_FILE = 2_000_000
# Only these messages show their contents. Others can hold a serial number or user ID.
OPEN = {(0x00, 0x01): "version", (0x00, 0x4F): "installed release", (0x00, 0x42): "update progress"}
NAMES = OPEN | {
    (0x00, 0x32): "activation", (0x00, 0x07): "enter update", (0x00, 0x08): "prepare update",
    (0x00, 0x0A): "check update", (0x00, 0x0B): "restart", (0x00, 0x2A): "send file", (0x00, 0x41): "update control",
    (0x00, 0x82): "register", (0x00, 0x83): "enter update", (0x00, 0x84): "prepare update",
    (0x00, 0x85): "start update",
}
SHOWN_BYTES = 26

_lock = threading.Lock()
_entries = deque(maxlen=KEPT)
_hidden = set()
_count = 0
_path = None


def hide(value):
    """Replace this value in every later entry, in case an error message repeats it."""
    if isinstance(value, str) and len(value) >= 4:
        with _lock:
            _hidden.add(value)


def save_to(path):
    """Also write every later entry to this file, after what it already holds."""
    global _path
    with _lock:
        _path = path


def saved_to():
    return _path


def _write(entry):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(entry['time']))} {entry['kind']:5} {entry['text']}\n"
    data = line.encode("utf-8", "backslashreplace")
    # A full disk or a folder without access must not stop an update.
    with contextlib.suppress(OSError):
        os.makedirs(os.path.dirname(_path), mode=0o700, exist_ok=True)
        if os.path.exists(_path) and os.path.getsize(_path) + len(data) > MAX_FILE:
            os.replace(_path, f"{_path}.old")
        # Opened for each entry, so nothing is lost in a crash. Only this computer's user can read it.
        with open(os.open(_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "ab") as f:
            f.write(data)


def add(kind, text):
    global _count
    text = text.replace(os.path.expanduser("~"), "~")
    with _lock:
        for value in sorted(_hidden, key=len, reverse=True):
            text = text.replace(value, "[hidden]")
        _count += 1
        entry = {"id": _count, "time": time.time(), "kind": kind, "text": text[:MAX_TEXT]}
        _entries.append(entry)
        if _path:
            _write(entry)


def entries(after=0):
    with _lock:
        return [entry for entry in _entries if entry["id"] > after]


def clear():
    """Empty the Logs view. The file stays."""
    with _lock:
        _entries.clear()


def files():
    """Return the paths of the saved log."""
    return [_path, f"{_path}.old"] if _path else []


def remove_files():
    with _lock:
        for path in files():
            with contextlib.suppress(FileNotFoundError):
                os.remove(path)


def packet(direction, item):
    """Record a USB message, with its contents only when they are known to be harmless."""
    command = item.command_set, item.command
    kind = "reply" if item.is_reply else "request" if direction == "sent" else "push"
    text = (
        f"{direction} {NAMES.get(command, 'unknown')} {kind} {item.command_set:#04x}:{item.command:#04x} "
        f"{item.sender.kind:02X}:{item.sender.index} to {item.receiver.kind:02X}:{item.receiver.index}, "
        f"number {item.sequence}, {len(item.payload)} bytes"
    )
    if command in OPEN and item.payload:
        text += ": " + item.payload[:SHOWN_BYTES].hex(" ")
    elif command in NAMES and item.payload:
        text += f", starts with {item.payload[0]:#04x}"
    add("usb", text)
