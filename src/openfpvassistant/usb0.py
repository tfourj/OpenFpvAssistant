"""Talks to a device through libusb0.sys, the Windows driver that comes with DJI Assistant 2.

libusb cannot open it. The requests are from driver_api.h of libusb-win32, the open source driver.
"""

import contextlib
import ctypes
import struct

from . import log
from .transport import READ_SIZE, VENDOR, TransportError

GENERIC_READ_WRITE = 0xC0000000
SHARE_READ_WRITE = 3
OPEN_EXISTING = 3
OVERLAPPED_IO = 0x40000000
INVALID_HANDLE = ctypes.c_void_p(-1).value
WAIT_TIMEOUT = 0x102
INFINITE = 0xFFFFFFFF
ERROR_BUSY = 170
ERROR_CANCELLED = 995
ERROR_PENDING = 997

# The driver numbers its devices from 1.
MAX_DEVICES = 255
DEVICE_DESCRIPTOR, CONFIGURATION_DESCRIPTOR = 1, 2


def _code(function, method=0):
    return 0x22 << 16 | function << 2 | method


SET_CONFIGURATION = _code(0x801)
GET_DESCRIPTOR = _code(0x809)
WRITE = _code(0x80A, 1)
READ = _code(0x80B, 2)
CLAIM = _code(0x815)
RELEASE = _code(0x816)


class DriverError(Exception):
    def __init__(self, code):
        super().__init__(f"Windows error {code}")
        self.code = code


class _Overlapped(ctypes.Structure):
    _fields_ = [
        ("internal", ctypes.c_void_p), ("internal_high", ctypes.c_void_p),
        ("offset", ctypes.c_uint32), ("offset_high", ctypes.c_uint32), ("event", ctypes.c_void_p),
    ]


def _kernel():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    pointer, number = ctypes.c_void_p, ctypes.c_uint32
    for name, result, *arguments in (
        ("CreateFileW", pointer, ctypes.c_wchar_p, number, number, pointer, number, number, pointer),
        ("CreateEventW", pointer, pointer, ctypes.c_int, ctypes.c_int, pointer),
        ("DeviceIoControl", ctypes.c_int, pointer, number, pointer, number, pointer, number, pointer, pointer),
        ("WaitForSingleObject", number, pointer, number),
        ("GetOverlappedResult", ctypes.c_int, pointer, pointer, pointer, ctypes.c_int),
        ("CancelIoEx", ctypes.c_int, pointer, pointer),
        ("CloseHandle", ctypes.c_int, pointer),
    ):
        function = getattr(kernel, name)
        function.restype, function.argtypes = result, arguments
    return kernel


class Handle:
    """An open device of the driver."""

    def __init__(self, handle, kernel):
        self._handle = handle
        self._kernel = kernel

    def request(self, code, values=(), data=None, timeout=1000):
        """Run a request and return the size of what was moved to or from data, or None after the timeout."""
        kernel = self._kernel
        # A libusb_request: the timeout and up to five numbers.
        request = ctypes.create_string_buffer(struct.pack("<6I", timeout, *values, *(0,) * (5 - len(values))), 24)
        event = kernel.CreateEventW(None, True, False, None)
        if not event:
            raise DriverError(ctypes.get_last_error())
        overlapped = _Overlapped(event=event)
        moved = ctypes.c_uint32()
        late = False
        try:
            size = len(data) if data is not None else 0
            if not kernel.DeviceIoControl(
                self._handle, code, request, len(request), data, size, None, ctypes.byref(overlapped),
            ):
                if (error := ctypes.get_last_error()) != ERROR_PENDING:
                    raise DriverError(error)
                if kernel.WaitForSingleObject(event, timeout) == WAIT_TIMEOUT:
                    late = True
                    kernel.CancelIoEx(self._handle, ctypes.byref(overlapped))
            # Windows writes to the buffers until the request has ended, also a cancelled one. It can still succeed.
            if not kernel.GetOverlappedResult(self._handle, ctypes.byref(overlapped), ctypes.byref(moved), True):
                error = ctypes.get_last_error()
                if late and error == ERROR_CANCELLED:
                    return None
                raise DriverError(error)
            return moved.value
        finally:
            kernel.CloseHandle(event)

    def close(self):
        # The driver releases the interface too.
        if self._handle is not None:
            self._kernel.CloseHandle(self._handle)
            self._handle = None


def open_handle(path):
    """Open a device by its path, or return None if there is none."""
    kernel = _kernel()
    handle = kernel.CreateFileW(
        path, GENERIC_READ_WRITE, SHARE_READ_WRITE, None, OPEN_EXISTING, OVERLAPPED_IO, None,
    )
    return None if handle in (None, INVALID_HANDLE) else Handle(handle, kernel)


def _descriptor(handle, kind, size):
    data = ctypes.create_string_buffer(size)
    moved = handle.request(GET_DESCRIPTOR, (kind,), data)
    return data.raw[:moved or 0]


def _is_product(handle, product):
    found = _descriptor(handle, DEVICE_DESCRIPTOR, 18)
    return len(found) == 18 and struct.unpack_from("<2H", found, 8) == (VENDOR, product)


def _claim(handle, interface):
    try:
        done = handle.request(CLAIM, (interface,))
    except DriverError as e:
        if e.code == ERROR_BUSY:
            raise
        # The driver needs a configuration first. It normally chooses one itself.
        configuration = _descriptor(handle, CONFIGURATION_DESCRIPTOR, 9)
        if len(configuration) < 9:
            raise
        handle.request(SET_CONFIGURATION, (configuration[5],))
        done = handle.request(CLAIM, (interface,))
    if done is None:
        raise DriverError(ERROR_CANCELLED)


class Usb0Transport:
    """Reads and writes like BulkTransport."""

    def __init__(self, product, endpoints):
        self._endpoints = endpoints
        self._handle = self._find(product)
        log.add("usb", "using the driver from DJI Assistant 2")

    def _find(self, product):
        # Every interface with this driver is a device of its own, so only one of them has the right interface.
        problem = None
        for number in range(1, MAX_DEVICES + 1):
            handle = open_handle(rf"\\.\libusb0-{number:04}")
            if handle is None:
                continue
            try:
                if _is_product(handle, product):
                    _claim(handle, self._endpoints.interface)
                    return handle
            except DriverError as e:
                if problem is None or e.code == ERROR_BUSY:
                    problem = e
            handle.close()
        if problem is None:
            raise TransportError("the driver from DJI Assistant 2 is not used for this device, see USB driver in Settings")
        if problem.code == ERROR_BUSY:
            raise TransportError("another app is using the device, close DJI Assistant 2")
        raise TransportError(f"the driver from DJI Assistant 2 cannot open the device ({problem})")

    def write(self, data):
        try:
            sent = self._handle.request(WRITE, (self._endpoints.write,), ctypes.create_string_buffer(data, len(data)))
        except DriverError as e:
            raise TransportError(f"USB write failed: {e}")
        if sent != len(data):
            raise TransportError(f"USB write failed: {sent or 0} of {len(data)} bytes were sent")

    def read(self, timeout):
        data = ctypes.create_string_buffer(READ_SIZE)
        try:
            size = self._handle.request(READ, (self._endpoints.read,), data, max(1, int(timeout * 1000)))
        except DriverError as e:
            raise TransportError(f"USB read failed: {e}")
        return data.raw[:size or 0]

    def close(self):
        with contextlib.suppress(DriverError):
            self._handle.request(RELEASE, (self._endpoints.interface,))
        self._handle.close()
