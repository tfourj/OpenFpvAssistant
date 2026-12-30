"""Ethernet frames over the goggles' USB network interface, without the system's driver."""

import contextlib
import struct
import sys
import time

from . import log
from .transport import TransportError

CONTROL = 0
DATA = 1
READ = 0x81
WRITE = 0x01
PACKET_SIZE = 512
MAX_TRANSFER = 16384
VERSION = 1, 0
PACKET = 0x00000001
INITIALIZE = 0x00000002
HALT = 0x00000003
QUERY = 0x00000004
SET = 0x00000005
REPLY = 0x80000000
OWN_ADDRESS = 0x01010101
PACKET_FILTER = 0x0001010E
# Frames sent to this computer or to everyone.
WANTED = 0x01 | 0x08
HEADER = 44


def pack_frame(frame):
    data = struct.pack("<11I", PACKET, HEADER + len(frame), HEADER - 8, len(frame), *(0,) * 7) + frame
    # A transfer that fills its last USB packet would not be seen as finished.
    return data if len(data) % PACKET_SIZE else data + b"\0"


def unpack_frames(data):
    """Return the frames in one transfer, skipping anything that is not whole."""
    frames = []
    while len(data) >= HEADER:
        kind, length, offset, size = struct.unpack_from("<4I", data)
        if kind != PACKET or length < HEADER or length > len(data) or 8 + offset + size > length:
            break
        frames.append(data[8 + offset:8 + offset + size])
        data = data[length:]
    return frames


class RndisLink:
    """Opens the network interface of a device. Changes nothing on the device."""

    def __init__(self, device):
        import usb.core
        import usb.util

        self._usb = usb
        self._device = device
        self._request = 0
        self._claimed = []
        self._detached = []
        try:
            interface = usb.util.find_descriptor(device.get_active_configuration(), bInterfaceNumber=DATA)
            if interface is None or {e.bEndpointAddress for e in interface} != {READ, WRITE}:
                raise TransportError("the device has no known network interface")
            self._detach_driver()
            for number in (CONTROL, DATA):
                usb.util.claim_interface(device, number)
                self._claimed.append(number)
            self._ask(INITIALIZE, struct.pack("<3I", *VERSION, MAX_TRANSFER))
            self.address = self._query(OWN_ADDRESS)
            if len(self.address) != 6:
                raise TransportError("the network interface gave no address")
            self._ask(SET, struct.pack("<5I", PACKET_FILTER, 4, 20, 0, WANTED))
        except usb.core.USBError as e:
            self.close()
            raise TransportError(f"cannot open the USB network interface: {e}")
        except TransportError:
            self.close()
            raise
        log.add("usb", "opened the USB network interface")

    def _detach_driver(self):
        """Linux uses the interface for a network connection of its own, which has to end first."""
        if not sys.platform.startswith("linux"):
            return
        # The driver holds both interfaces and leaves both when it is taken off the first.
        for number in (CONTROL, DATA):
            if self._device.is_kernel_driver_active(number):
                self._device.detach_kernel_driver(number)
                self._detached.append(number)

    def _ask(self, kind, body):
        self._request += 1
        message = struct.pack("<3I", kind, 12 + len(body), self._request) + body
        self._device.ctrl_transfer(0x21, 0x00, 0, CONTROL, message, timeout=1000)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            reply = bytes(self._device.ctrl_transfer(0xA1, 0x01, 0, CONTROL, 1025, timeout=1000))
            if len(reply) >= 16:
                got, _, request, status = struct.unpack_from("<4I", reply)
                if got == kind | REPLY and request == self._request:
                    if status:
                        raise TransportError(f"the network interface refused message {kind}, code {status:#x}")
                    return reply
            time.sleep(0.01)
        raise TransportError("the network interface does not answer")

    def _query(self, name):
        reply = self._ask(QUERY, struct.pack("<4I", name, 0, 0, 0))
        if len(reply) < 24:
            return b""
        size, offset = struct.unpack_from("<2I", reply, 16)
        return reply[8 + offset:8 + offset + size]

    def send(self, frame):
        try:
            self._device.write(WRITE, pack_frame(frame), timeout=1000)
        except self._usb.core.USBError as e:
            raise TransportError(f"USB network write failed: {e}")

    def receive(self, timeout):
        try:
            data = self._device.read(READ, MAX_TRANSFER, timeout=max(1, int(timeout * 1000)))
        except self._usb.core.USBTimeoutError:
            return []
        except self._usb.core.USBError as e:
            raise TransportError(f"USB network read failed: {e}")
        return unpack_frames(bytes(data))

    def close(self):
        errors = self._usb.core.USBError
        if DATA in self._claimed:
            with contextlib.suppress(errors):
                self._device.ctrl_transfer(0x21, 0x00, 0, CONTROL, struct.pack("<3I", HALT, 12, 0), timeout=1000)
        for number in self._claimed:
            with contextlib.suppress(errors):
                self._usb.util.release_interface(self._device, number)
        self._claimed = []
        for number in self._detached:
            with contextlib.suppress(errors):
                self._device.attach_kernel_driver(number)
        self._detached = []
        self._usb.util.dispose_resources(self._device)
