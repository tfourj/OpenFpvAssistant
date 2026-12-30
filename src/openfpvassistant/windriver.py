"""Says which driver Windows uses for the interfaces of a DJI device. The app can only use some of them."""

import re
import sys

ENUM = r"SYSTEM\CurrentControlSet\Enum"
# DJI Assistant 2 brings libusb0, which libusb cannot open without another library.
USABLE = {"winusb", "libusbk"}


def is_needed():
    return sys.platform == "win32"


def _subkeys(path):
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return [winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0])]
    except OSError:
        return []


def _service(path):
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return str(winreg.QueryValueEx(key, "Service")[0])
    except OSError:
        return None


def _is_present(instance):
    """Windows also remembers devices that are not connected anymore."""
    import ctypes

    node = ctypes.c_ulong()
    return ctypes.windll.cfgmgr32.CM_Locate_DevNodeW(ctypes.byref(node), instance, 0) == 0


def drivers(vendor, product):
    """Return the driver of each interface of a connected device, None for an interface without one."""
    found = {}
    wanted = re.compile(rf"VID_{vendor:04X}&PID_{product:04X}&MI_([0-9A-F]{{2}})", re.IGNORECASE)
    for name in _subkeys(rf"{ENUM}\USB"):
        if not (match := wanted.fullmatch(name)):
            continue
        for instance in _subkeys(rf"{ENUM}\USB\{name}"):
            if _is_present(rf"USB\{name}\{instance}"):
                found[int(match[1], 16)] = _service(rf"{ENUM}\USB\{name}\{instance}")
    return found


def describe(found):
    return ", ".join(f"{number}: {found[number] or 'none'}" for number in sorted(found)) or "none found"


def status(vendor, interfaces):
    """Return the state for connected devices, given as {product: interface}: ready, missing or unknown."""
    if not interfaces:
        return {"state": "unknown"}
    for product, interface in interfaces.items():
        driver = drivers(vendor, product).get(interface)
        if (driver or "").lower() not in USABLE:
            return {"state": "missing", "interface": interface, "driver": driver}
    return {"state": "ready"}
