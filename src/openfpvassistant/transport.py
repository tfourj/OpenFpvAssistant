"""USB connections to a device: a bulk interface through libusb, or a USB serial port."""

import contextlib
import errno
import time
from dataclasses import dataclass

from . import log, udev, windriver

VENDOR = 0x2CA3
BAUD_RATE = 115200
READ_SIZE = 16384
NOT_RESPONDING = "the device is not responding, turn it on and reconnect the cable"
NO_ACCESS = "no permission to open the device, add the udev rule from Settings and reconnect it"
NO_DRIVER = "Windows has no driver for this device that the app can use, see USB driver in Settings"
RESET_WAIT = 8.0


class TransportError(Exception):
    pass


@dataclass(frozen=True)
class Endpoints:
    interface: int
    read: int
    write: int


# From DJIUSBEndpointFactory in DJI Assistant 2. Other products use the default.
DEFAULT_ENDPOINTS = Endpoints(4, 0x85, 0x04)
ENDPOINTS = {
    0x1020: Endpoints(0, 0x81, 0x01),
    0x1021: Endpoints(0, 0x81, 0x01),
    0x1022: Endpoints(2, 0x82, 0x01),
    0x1023: Endpoints(1, 0x83, 0x02),
}


def find_endpoints(product):
    return ENDPOINTS.get(product, DEFAULT_ENDPOINTS)


@dataclass(frozen=True)
class Port:
    kind: str
    name: str
    product: int
    handle: object

    def open(self):
        if self.kind == "serial":
            transport = SerialTransport(self.name)
        elif windriver.is_needed() and self._windows_driver() == windriver.DJI:
            transport = self._open_usb0()
        else:
            transport = BulkTransport(self.handle)
        # A reset can change the name, so the open connection tells the current one.
        transport.name = self.name
        return transport

    def _windows_driver(self):
        return windriver.pick(VENDOR, self.product, find_endpoints(self.product).interface)

    def _open_usb0(self):
        from .usb0 import Usb0Transport

        # That driver does not tell which of them it opened.
        if sum(port.product == self.product for port in _find_bulk()) > 1:
            raise TransportError("two devices of the same kind are connected, disconnect one of them")
        return Usb0Transport(self.product, find_endpoints(self.product))


class StuckError(TransportError):
    """The computer lists the device, but it answers nothing."""


def find_ports():
    return _find_bulk() + _find_serial()


def list_connected():
    """Name what is plugged in, without opening it or sending it anything. A replugged device gets another name."""
    ports = sorted(find_ports(), key=lambda port: port.name)
    return [{"name": port.name, "kind": port.kind, "product": port.product} for port in ports]


def _find_bulk():
    import libusb_package
    import usb.core

    backend = libusb_package.get_libusb1_backend()
    if backend is None:
        raise TransportError("libusb is not available")
    try:
        devices = list(usb.core.find(find_all=True, idVendor=VENDOR, backend=backend))
    except usb.core.USBError as e:
        raise TransportError(f"cannot list USB devices: {e}")
    ports = []
    for device in devices:
        name = f"usb:{device.bus}:{device.address}"
        ports.append(Port("usb", name, device.idProduct, device))
    return ports


def _find_serial():
    from serial.tools import list_ports

    found = [p for p in list_ports.comports() if p.vid == VENDOR]
    # macOS lists a port twice, the tty one blocks until the device answers.
    return [Port("serial", p.device, p.pid, None) for p in found if not p.device.startswith("/dev/tty.")]


def _is_refused(error):
    return udev.is_needed() and error.errno == errno.EACCES


def usb_access(ports):
    """Return what Settings shows about opening the listed ports, or None where nothing is needed."""
    if windriver.is_needed():
        products = {port["product"] for port in ports if port["kind"] == "usb"}
        interfaces = {product: find_endpoints(product).interface for product in products}
        return {"system": "windows"} | windriver.status(VENDOR, interfaces)
    access = udev.status([port["name"] for port in ports])
    return access and {"system": "linux"} | access


def reset_stuck(port):
    """Reset the USB link, as replugging the cable would, and return the port once it is back."""
    import usb.core

    try:
        port.handle.reset()
    except usb.core.USBError as e:
        # The device can come back under a new address, which ends the old connection.
        if e.errno not in (errno.ENODEV, errno.ENOENT):
            raise TransportError(f"{NOT_RESPONDING} ({e})")
    deadline = time.monotonic() + RESET_WAIT
    while time.monotonic() < deadline:
        time.sleep(0.5)
        for found in _find_bulk():
            if found.product == port.product and _answers(found.handle):
                return found
    raise TransportError(NOT_RESPONDING)


def _answers(device):
    import usb.core

    try:
        device.ctrl_transfer(0x80, 0, 0, 0, 2, timeout=1000)
    except usb.core.USBError as e:
        if e.errno in (errno.EIO, errno.ETIMEDOUT):
            return False
    return True


class BulkTransport:
    def __init__(self, device):
        import usb.core
        import usb.util

        self._usb = usb
        self._device = device
        self._endpoints = find_endpoints(device.idProduct)
        if not _answers(device):
            raise StuckError(NOT_RESPONDING)
        try:
            # The active configuration is kept, since changing it would reset the other interfaces.
            configuration = device.get_active_configuration()
            interface = usb.util.find_descriptor(
                configuration, bInterfaceNumber=self._endpoints.interface, bAlternateSetting=0,
            )
            addresses = {e.bEndpointAddress for e in interface} if interface is not None else set()
            if not {self._endpoints.read, self._endpoints.write} <= addresses:
                raise TransportError(f"product {device.idProduct:#06x} has no known control interface")
            usb.util.claim_interface(device, self._endpoints.interface)
        except usb.core.USBError as e:
            if _is_refused(e):
                raise TransportError(NO_ACCESS)
            # libusb's answer when no interface has a driver it can use.
            if windriver.is_needed() and e.errno == errno.ENOENT:
                found = windriver.drivers(VENDOR, device.idProduct)
                log.add("usb", f"drivers of the interfaces: {windriver.describe(found)}")
                raise TransportError(NO_DRIVER)
            raise TransportError(f"cannot open the USB interface, is another app using it? ({e})")

    def write(self, data):
        try:
            self._device.write(self._endpoints.write, data, timeout=1000)
        except self._usb.core.USBError as e:
            raise TransportError(f"USB write failed: {e}")

    def read(self, timeout):
        try:
            return bytes(self._device.read(self._endpoints.read, READ_SIZE, timeout=max(1, int(timeout * 1000))))
        except self._usb.core.USBTimeoutError:
            return b""
        except self._usb.core.USBError as e:
            raise TransportError(f"USB read failed: {e}")

    def close(self):
        with contextlib.suppress(self._usb.core.USBError):
            self._usb.util.release_interface(self._device, self._endpoints.interface)
        self._usb.util.dispose_resources(self._device)


class SerialTransport:
    def __init__(self, name):
        import serial

        self._error = serial.SerialException
        try:
            self._port = serial.Serial(name, BAUD_RATE, timeout=0.1, write_timeout=1)
        except (serial.SerialException, OSError) as e:
            if _is_refused(e):
                raise TransportError(NO_ACCESS)
            raise TransportError(f"cannot open {name}: {e}")

    def write(self, data):
        try:
            self._port.write(data)
        except (self._error, OSError) as e:
            raise TransportError(f"serial write failed: {e}")

    def read(self, timeout):
        try:
            self._port.timeout = timeout
            return self._port.read(max(1, self._port.in_waiting))
        except (self._error, OSError) as e:
            raise TransportError(f"serial read failed: {e}")

    def close(self):
        self._port.close()
