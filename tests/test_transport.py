import errno
from types import SimpleNamespace

import pytest
import usb.core
import usb.util

from openfpvassistant import device as device_module
from openfpvassistant import transport
from openfpvassistant.transport import BulkTransport, Port, TransportError


def open_device(monkeypatch, product, endpoints):
    claimed = []
    interface = [SimpleNamespace(bEndpointAddress=e) for e in endpoints]
    monkeypatch.setattr(usb.util, "find_descriptor", lambda c, **match: interface)
    monkeypatch.setattr(usb.util, "claim_interface", lambda d, number: claimed.append(number))
    device = SimpleNamespace(
        idProduct=product, get_active_configuration=lambda: None, ctrl_transfer=lambda *a, **k: b"\0\0",
    )
    return claimed, lambda: BulkTransport(device)


@pytest.mark.parametrize("product, endpoints, number", [(0x0020, (4, 0x85), 4), (0x1022, (0x82, 1), 2)])
def test_claims_the_control_interface(monkeypatch, product, endpoints, number):
    claimed, open_transport = open_device(monkeypatch, product, endpoints)
    open_transport()
    assert claimed == [number]


def test_leaves_unknown_interfaces_alone(monkeypatch):
    claimed, open_transport = open_device(monkeypatch, 0x0020, (0x81, 1))
    with pytest.raises(TransportError, match="no known control interface"):
        open_transport()
    assert claimed == []


class StuckDevice:
    idProduct = 0x0020

    def __init__(self, recovers):
        self.recovers = recovers
        self.resets = 0

    def ctrl_transfer(self, *args, **kwargs):
        if not (self.recovers and self.resets):
            raise usb.core.USBError("Input/Output Error", errno=errno.EIO)

    def reset(self):
        self.resets += 1

    def get_active_configuration(self):
        return None


def open_stuck(monkeypatch, recovers):
    stuck = StuckDevice(recovers)
    port = Port("usb", "usb:1:1", 0x0020, stuck)
    interface = [SimpleNamespace(bEndpointAddress=e) for e in (4, 0x85)]
    monkeypatch.setattr(usb.util, "find_descriptor", lambda c, **match: interface)
    monkeypatch.setattr(usb.util, "claim_interface", lambda d, number: None)
    monkeypatch.setattr(transport, "_find_bulk", lambda: [port])
    monkeypatch.setattr(transport, "RESET_WAIT", 0.6)
    return stuck, lambda: device_module._open(port)


def test_resets_a_stuck_device_once(monkeypatch):
    stuck, open_port = open_stuck(monkeypatch, recovers=True)
    assert isinstance(open_port(), BulkTransport)
    assert stuck.resets == 1


def test_says_when_a_device_stays_stuck(monkeypatch):
    stuck, open_port = open_stuck(monkeypatch, recovers=False)
    with pytest.raises(TransportError, match="turn it on and reconnect"):
        open_port()
    assert stuck.resets == 1


def test_connected_devices_are_listed_without_opening_them(monkeypatch):
    ports = [Port("usb", "usb:1:7", 0x1020, None), Port("serial", "/dev/cu.usb", 0x0021, None)]
    monkeypatch.setattr(transport, "find_ports", lambda: ports)
    assert transport.list_connected() == [
        {"name": "/dev/cu.usb", "kind": "serial", "product": 0x0021},
        {"name": "usb:1:7", "kind": "usb", "product": 0x1020},
    ]


def test_only_the_chosen_port_is_opened(monkeypatch):
    opened = []

    class Pretend:
        def __init__(self, name):
            self.name = name

        def close(self):
            pass

    def start(port):
        opened.append(port.name)
        return Pretend(port.name)

    ports = [Port("usb", "usb:1:7", 0x1020, None), Port("usb", "usb:1:8", 0x1020, None)]
    monkeypatch.setattr(device_module, "find_ports", lambda: ports)
    monkeypatch.setattr(device_module, "_open", start)
    use = device_module.use_connected
    assert use(lambda t: t, lambda d: d.port, "usb:1:8") == "usb:1:8" and opened == ["usb:1:8"]
    assert use(lambda t: t, lambda d: d.port, "usb:1:9") is None and len(opened) == 1
    assert use(lambda t: t, lambda d: d.port) == "usb:1:7"
