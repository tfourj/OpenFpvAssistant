import errno
import json
import sys

import pytest
import usb.core

from openfpvassistant import log, server, transport, windriver

DEVICE = "VID_2CA3&PID_0020"


@pytest.fixture
def registry(monkeypatch):
    """Pretend the N3 is connected, and that it was on another port before."""
    services = {"MI_00": "usbrndis6", "MI_04": None}
    usb_folder = rf"{windriver.ENUM}\USB"
    names = [f"{DEVICE}&{name}" for name in services]
    keys = {usb_folder: [DEVICE, "VID_1234&PID_0020&MI_04", *names]}
    keys |= {rf"{usb_folder}\{name}": ["old", "now"] for name in names}

    def service(path):
        *_, name, instance = path.split("\\")
        return services[name[-5:]] if instance == "now" else "WinUSB"

    monkeypatch.setattr(windriver.sys, "platform", "win32")
    monkeypatch.setattr(windriver, "_subkeys", lambda path: keys.get(path, []))
    monkeypatch.setattr(windriver, "_service", service)
    monkeypatch.setattr(windriver, "_is_present", lambda instance: instance.endswith("now"))
    return services


def test_reads_the_connected_interfaces(registry):
    found = windriver.drivers(0x2CA3, 0x0020)
    assert found == {0: "usbrndis6", 4: None}
    assert windriver.describe(found) == "0: usbrndis6, 4: none"
    assert windriver.drivers(0x2CA3, 0x0021) == {} and windriver.describe({}) == "none found"


@pytest.mark.parametrize("driver, state", [
    (None, "missing"), ("libusb0", "missing"), ("libusb0_device", "missing"), ("WinUSB", "ready"), ("WINUSB", "ready"), ("libusbK", "ready"),
])
def test_status(registry, driver, state):
    registry["MI_04"] = driver
    assert windriver.status(0x2CA3, {0x0020: 4})["state"] == state


def test_settings_page_gets_the_status(client, registry, monkeypatch):
    client.app.demo = False
    ports = [{"name": "usb:4:10", "kind": "usb", "product": 0x0020}]
    monkeypatch.setattr(server, "list_connected", lambda: ports)
    ask = lambda: json.loads(client("/api/device/access")[1])  # noqa: E731
    assert ask() == {"system": "windows", "state": "missing", "interface": 4, "driver": None}
    ports.clear()
    assert ask() == {"system": "windows", "state": "unknown"}


def test_says_when_the_driver_is_missing(registry):
    class NoDriver:
        idProduct = 0x0020

        def ctrl_transfer(self, *args, **values):
            raise usb.core.USBError("Entity not found", errno=errno.ENOENT)

        get_active_configuration = ctrl_transfer

    with pytest.raises(transport.TransportError, match="no driver"):
        transport.BulkTransport(NoDriver())
    assert log.entries(0)[-1]["text"] == "drivers of the interfaces: 0: usbrndis6, 4: none"


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows itself")
def test_asks_windows():
    assert windriver._is_present(r"HTREE\ROOT\0") and not windriver._is_present(r"USB\NOT\THERE")
    assert windriver._subkeys(windriver.ENUM) and windriver._subkeys(r"NOT\THERE") == []
    assert windriver._service(r"NOT\THERE") is None and windriver.drivers(0x2CA3, 0x0020) == {}
