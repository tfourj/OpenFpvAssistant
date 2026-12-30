import ctypes
import struct
import sys

import pytest

from openfpvassistant import usb0
from openfpvassistant.transport import DEFAULT_ENDPOINTS, TransportError


class PretendDriver:
    """One device of the driver, with the interfaces it was installed for."""

    def __init__(self, product=0x0020, interfaces=(4,), configured=True, busy=False):
        self.product, self.interfaces, self.configured, self.busy = product, interfaces, configured, busy
        self.calls, self.written, self.waiting, self.closed = [], [], [], False

    def request(self, code, values=(), data=None, timeout=1000):
        self.calls.append((code, *values))
        if code == usb0.GET_DESCRIPTOR:
            device = struct.pack("<8x2H6x", 0x2CA3, self.product)
            reply = device if values[0] == usb0.DEVICE_DESCRIPTOR else bytes([9, 2, 32, 0, 1, 7, 0, 0, 0])
            data[:len(reply)] = reply
            return len(reply)
        if code == usb0.SET_CONFIGURATION:
            assert values == (7,)
            self.configured = True
        if code == usb0.CLAIM:
            if self.busy:
                raise usb0.DriverError(usb0.ERROR_BUSY)
            if not self.configured:
                raise usb0.DriverError(22)
            if values[0] not in self.interfaces:
                raise usb0.DriverError(87)
        if code == usb0.WRITE:
            self.written.append(data.raw)
            return len(data)
        if code == usb0.READ:
            if not self.waiting:
                return None
            reply = self.waiting.pop(0)
            data[:len(reply)] = reply
            return len(reply)
        return 0

    def close(self):
        self.closed = True


@pytest.fixture
def devices(monkeypatch):
    found = {}
    monkeypatch.setattr(usb0, "open_handle", lambda path: found.get(int(path.removeprefix(r"\\.\libusb0-"))))
    return found


def open_transport():
    return usb0.Usb0Transport(0x0020, DEFAULT_ENDPOINTS)


def test_request_codes():
    assert (usb0.CLAIM, usb0.WRITE, usb0.READ) == (0x222054, 0x222029, 0x22202E)


def test_finds_the_interface_and_moves_data(devices):
    devices.update({1: PretendDriver(0x1020), 3: PretendDriver(interfaces=(2,)), 7: PretendDriver()})
    transport = open_transport()
    assert devices[1].closed and devices[3].closed and not devices[7].closed
    assert (usb0.CLAIM, 4) not in devices[1].calls
    transport.write(b"hello")
    assert devices[7].written == [b"hello"] and devices[7].calls[-1] == (usb0.WRITE, 0x04)
    devices[7].waiting.append(b"reply")
    assert transport.read(0.1) == b"reply" and transport.read(0.1) == b""
    assert devices[7].calls[-1] == (usb0.READ, 0x85)
    transport.close()
    assert devices[7].calls[-1] == (usb0.RELEASE, 4) and devices[7].closed


def test_sets_a_configuration_when_there_is_none(devices):
    devices[1] = PretendDriver(configured=False)
    open_transport()
    assert devices[1].configured


@pytest.mark.parametrize("found, message", [
    ({}, "not used for this device"), ({1: PretendDriver(busy=True)}, "close DJI Assistant 2"),
    ({1: PretendDriver(interfaces=(2,))}, "Windows error 87"),
])
def test_says_what_is_wrong(devices, found, message):
    devices.update(found)
    with pytest.raises(TransportError, match=message):
        open_transport()
    assert all(device.closed for device in found.values())


def test_short_write_is_an_error(devices, monkeypatch):
    devices[1] = PretendDriver()
    transport = open_transport()
    monkeypatch.setattr(devices[1], "request", lambda *args: None)
    with pytest.raises(TransportError, match="0 of 5"):
        transport.write(b"hello")


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows itself")
def test_windows_requests():
    """A pipe waits for a connection as a device waits for data."""
    listen, already_connected = 0x110008, 535
    assert usb0.open_handle(r"\\.\libusb0-9999") is None
    kernel = usb0._kernel()
    create = kernel.CreateNamedPipeW
    create.restype = ctypes.c_void_p
    create.argtypes = [ctypes.c_wchar_p, *[ctypes.c_uint32] * 6, ctypes.c_void_p]
    path = r"\\.\pipe\openfpvassistant-test"
    server = usb0.Handle(create(path, 3 | usb0.OVERLAPPED_IO, 0, 1, 512, 512, 0, None), kernel)
    assert server.request(listen, timeout=50) is None
    client = usb0.open_handle(path)
    assert client is not None
    with pytest.raises(usb0.DriverError) as raised:
        server.request(listen, timeout=50)
    assert raised.value.code == already_connected
    client.close()
    server.close()
