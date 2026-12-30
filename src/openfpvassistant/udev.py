"""Says whether Linux lets this user open DJI devices, and adds the udev rule that this needs."""

import glob
import os
import shlex
import subprocess
import sys

FILE = "/etc/udev/rules.d/70-dji-usb.rules"
FOLDERS = ("/etc/udev/rules.d", "/run/udev/rules.d", "/usr/local/lib/udev/rules.d", "/usr/lib/udev/rules.d",
           "/lib/udev/rules.d")
# Gives the user at the computer access, for USB interfaces and serial ports.
RULES = (
    'SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ATTR{idVendor}=="2ca3", TAG+="uaccess"',
    'SUBSYSTEM=="tty", ATTRS{idVendor}=="2ca3", TAG+="uaccess"',
)

# Applies the new rule to devices that are already plugged in.
APPLY = ("udevadm trigger --action=change --subsystem-match=usb --subsystem-match=tty "
         "--property-match=ID_VENDOR_ID=2ca3 && udevadm settle --timeout=3")
# What pkexec returns when the user closes the prompt, and when it may not or cannot ask.
CLOSED, REFUSED = 126, 127


class AccessError(Exception):
    pass


def is_needed():
    return sys.platform.startswith("linux")


def command():
    """Return the shell command that adds the rule."""
    return f"printf '%s\\n' {_quoted_rules()} | sudo tee {FILE} && sudo udevadm control --reload"


def _quoted_rules():
    return " ".join(map(shlex.quote, RULES))


def allow(environment):
    """Add the rule as root, after the system asked the user for it."""
    script = f"set -e; umask 022; mkdir -p {os.path.dirname(FILE)}; printf '%s\\n' {_quoted_rules()} > {FILE}; " \
             f"udevadm control --reload; {{ {APPLY}; }} || true"
    try:
        result = subprocess.run(["pkexec", "/bin/sh", "-c", script], stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, errors="replace", env=environment)
    except FileNotFoundError:
        raise AccessError("this system has no pkexec to ask for permission, add the rule manually")
    if result.returncode == CLOSED:
        raise AccessError("permission was not given")
    if result.returncode == REFUSED:
        raise AccessError("the system could not ask for permission, add the rule manually")
    if result.returncode:
        reason = (result.stderr.strip().splitlines() or [f"error {result.returncode}"])[-1]
        raise AccessError(f"the rule could not be added ({reason})")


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
