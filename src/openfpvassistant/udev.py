"""Says whether Linux lets this user open DJI devices, which needs a udev rule."""

import glob
import os
import shlex
import sys

FILE = "/etc/udev/rules.d/70-dji-usb.rules"
FOLDERS = ("/etc/udev/rules.d", "/run/udev/rules.d", "/usr/local/lib/udev/rules.d", "/usr/lib/udev/rules.d",
           "/lib/udev/rules.d")
# Gives the user at the computer access, for USB interfaces and serial ports.
RULES = (
    'SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="2ca3", TAG+="uaccess"',
    'SUBSYSTEM=="tty", ATTRS{idVendor}=="2ca3", TAG+="uaccess"',
)


def is_needed():
    return sys.platform.startswith("linux")


def command():
    """Return the shell command that adds the rule."""
    lines = " ".join(map(shlex.quote, RULES))
    return f"printf '%s\\n' {lines} | sudo tee {FILE} && sudo udevadm control --reload"


def has_rule():
    for folder in FOLDERS:
        for path in glob.glob(os.path.join(folder, "*.rules")):
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    if any(map(_gives_access, f)):
                        return True
            except OSError:
                continue
    return False


def _gives_access(line):
    # Other rules for these devices can be there too, such as one for the network address.
    line = line.strip()
    return not line.startswith("#") and "2ca3" in line.lower() and any(word in line for word in ("uaccess", "MODE"))


def can_open(name):
    """Say whether this user may open a port by its name, such as usb:1:7 or /dev/ttyACM0."""
    if name.startswith("usb:"):
        _, bus, address = name.split(":")
        name = f"/dev/bus/usb/{int(bus):03}/{int(address):03}"
    return os.access(name, os.R_OK | os.W_OK)


def status(names):
    """Return the state for the connected ports: ready, reconnect or missing. None on other systems."""
    if not is_needed():
        return None
    if names and all(map(can_open, names)):
        state = "ready"
    elif has_rule():
        state = "reconnect" if names else "ready"
    else:
        state = "missing"
    return {"state": state, "command": command()}
