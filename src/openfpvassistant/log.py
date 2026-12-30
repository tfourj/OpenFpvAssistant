"""What the app did lately, for the Logs view. It is kept in memory only and holds no private values."""

import os
import threading
import time
from collections import deque

KEPT = 2000
MAX_TEXT = 2000
# Only these messages show their contents. Others can hold a serial number or user ID.
OPEN = {(0x00, 0x01): "version", (0x00, 0x4F): "installed release", (0x00, 0x42): "update progress"}
NAMES = OPEN | {
    (0x00, 0x32): "activation", (0x00, 0x07): "enter update", (0x00, 0x08): "prepare update",
    (0x00, 0x0A): "check update", (0x00, 0x0B): "restart", (0x00, 0x2A): "send file", (0x00, 0x41): "update control",
}
SHOWN_BYTES = 26

_lock = threading.Lock()
_entries = deque(maxlen=KEPT)
_hidden = set()
_count = 0


def hide(value):
    """Replace this value in every later entry, in case an error message repeats it."""
    if isinstance(value, str) and len(value) >= 4:
        with _lock:
            _hidden.add(value)


def add(kind, text):
    global _count
    text = text.replace(os.path.expanduser("~"), "~")
    with _lock:
        for value in sorted(_hidden, key=len, reverse=True):
            text = text.replace(value, "[hidden]")
        _count += 1
        _entries.append({"id": _count, "time": time.time(), "kind": kind, "text": text[:MAX_TEXT]})


def entries(after=0):
    with _lock:
        return [entry for entry in _entries if entry["id"] > after]


def clear():
    with _lock:
        _entries.clear()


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
