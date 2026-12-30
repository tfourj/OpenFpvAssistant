"""Reads a device's identity and activation status. Every command here only reads."""

import contextlib
import enum
import struct
import time
from dataclasses import dataclass

from . import firmware, log
from .duml import NEEDS_REPLY, Address, Decoder, Packet
from .transport import StuckError, TransportError, find_ports, reset_stuck

PC = Address(0x0A, 1)
ANY = Address(0x1F)
# What Assistant uses when a device does not report its release.
NO_PACKAGE = "00.00.0000"
PACKAGE_TRIES = 3
# Asks for a part of the installed config. A Goggles 3 never sends more than this at once.
CONFIG, CONFIG_PART = 1, 256
MAX_CONFIG = 256 * 1024


@dataclass(frozen=True)
class Modules:
    firmware: Address
    activation: Address
    package: Address


# The module that answers first may know neither, so each product lists who to ask.
GOGGLES = Modules(firmware=Address(0x1C, 5), activation=Address(0x1C, 4), package=Address(0x0F, 2))
# Which module of an Air Unit knows its release is not known.
AIR_UNIT = Modules(firmware=Address(8, 2), activation=Address(8, 4), package=Address(8, 2))
MODULES = {"zv902": GOGGLES, "zv300": GOGGLES, "za530": AIR_UNIT, "za5305": AIR_UNIT}


class DeviceError(Exception):
    pass


class ReadCommand(enum.Enum):
    """The only commands this app can send: set, command, flags and payload."""

    VERSION = (0x00, 0x01, NEEDS_REPLY, b"")
    ACTIVATION = (0x00, 0x32, NEEDS_REPLY | 2, b"\x31\x31\0\0\0")
    # Asks for the header of the installed release, not for any file contents.
    PACKAGE = (0x00, 0x4F, NEEDS_REPLY, b"\4\0\0\0\0\xff\xff\xff\xff")


@dataclass(frozen=True)
class DeviceInfo:
    board: str
    product: str
    loader: str | None
    firmware: str | None
    activated: bool | None
    serial: str | None


def format_version(value):
    return ".".join(f"{part:02d}" for part in struct.pack(">I", value))


def product_id(board):
    """zv902 gl Ver.A is the board, zv902 is what DJI's server calls the product."""
    name = board.split()[0].lower() if board.split() else ""
    return name.rsplit("_", 1)[0]


def parse_version(payload):
    if len(payload) < 26:
        raise DeviceError("the version reply is too short")
    board = payload[2:18].split(b"\0")[0].decode("ascii", "replace").strip()
    loader, version = struct.unpack_from("<II", payload, 18)
    return board, format_version(loader), format_version(version)


def parse_activation(payload):
    if len(payload) < 20:
        raise DeviceError("the activation reply is too short")
    length = payload[19]
    serial = payload[20:20 + length]
    if len(serial) != length or not serial.isascii():
        raise DeviceError("the activation reply has an unknown layout")
    return bool(payload[1] & 1), serial.rstrip(b"\0").decode() or None


def parse_package(payload):
    """Return the installed release, written like DJI's version list does, such as 01.00.1600."""
    if len(payload) < 13 or struct.unpack_from("<I", payload, 1)[0] < 4:
        raise DeviceError("the release reply is too short")
    last, third, second, first = payload[9:13]
    return f"{first:02d}.{second:02d}.{third:02d}{last:02d}"


def parse_config_part(payload):
    """Return a part of the installed config and how many bytes are left after it."""
    if len(payload) < 9:
        raise DeviceError("the config reply is too short")
    size, left = struct.unpack_from("<II", payload, 1)
    part = payload[9:9 + size]
    if not size or len(part) != size:
        raise DeviceError("the config reply is not complete")
    return part, left


class Device:
    def __init__(self, transport):
        self._transport = transport
        self._decoder = Decoder()
        self._sequence = 0

    def close(self):
        self._transport.close()

    def request(self, command, receiver=ANY, timeout=1.0, tries=3, trying=lambda number: None):
        """Send a read command and return (sender, payload) of the matching reply.

        trying gets the number of each try before it is sent.
        """
        if not isinstance(command, ReadCommand):
            raise TypeError("only read commands can be sent")
        return self._exchange(*command.value, receiver, timeout, tries, trying)

    def _exchange(
        self, command_set, number, flags, payload, receiver, timeout=1.0, tries=3, trying=lambda number: None,
        accepted=(0,),
    ):
        for current in range(1, tries + 1):
            trying(current)
            self._sequence = self._sequence % 0xFFFF + 1
            packet = Packet(PC, receiver, self._sequence, flags, command_set, number, payload)
            self._send(packet)
            reply = self._wait(packet, timeout)
            if reply is None:
                log.add("usb", f"no reply to number {packet.sequence} in {timeout:g} s")
                continue
            if not reply.payload:
                raise DeviceError("the device sent an empty reply")
            if reply.payload[0] not in accepted:
                raise DeviceError(f"the device refused the request, code {reply.payload[0]:#04x}")
            return reply.sender, reply.payload
        raise DeviceError("no reply from the device")

    def _send(self, packet):
        log.packet("sent", packet)
        self._transport.write(packet.pack())

    def _receive(self, timeout):
        packets = self._decoder.feed(self._transport.read(timeout))
        for packet in packets:
            if not self._is_routine(packet):
                log.packet("got", packet)
        return packets

    def _wait(self, sent, timeout):
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            reply = None
            for packet in self._receive(left):
                same = (packet.sequence, packet.command_set, packet.command)
                if self._is_routine(packet):
                    continue
                if packet.is_reply and same == (sent.sequence, sent.command_set, sent.command):
                    reply = packet
                elif not packet.is_reply:
                    self._pushed(packet)
            if reply:
                return reply
        return None

    def _is_routine(self, packet):
        """Tell if a packet comes so often that it is not logged. It never answers a request."""
        return False

    def _pushed(self, packet):
        """Called for packets the device sends on its own."""

    def info(self):
        sender, payload = self.request(ReadCommand.VERSION)
        board = parse_version(payload)[0]
        product = product_id(board)
        modules = MODULES.get(product, Modules(sender, sender, sender))
        try:
            loader, version = parse_version(self.request(ReadCommand.VERSION, modules.firmware)[1])[1:]
        except DeviceError:
            loader = version = None
        activated = serial = None
        with contextlib.suppress(DeviceError):
            activated, serial = parse_activation(self.request(ReadCommand.ACTIVATION, modules.activation)[1])
        log.hide(serial)
        return DeviceInfo(board, product, loader, version, activated, serial)

    def package(self, product, progress=lambda text: None):
        """Read the installed release of a known product."""
        def trying(number):
            progress(f"Asking for the installed firmware, try {number} of {PACKAGE_TRIES}")

        module = MODULES[product].package
        try:
            return parse_package(self.request(ReadCommand.PACKAGE, module, 0.5, PACKAGE_TRIES, trying)[1])
        except DeviceError:
            return NO_PACKAGE


    def installed(self, product):
        """Read the config of the installed version from a known product, None if it does not give one."""
        data, left = b"", 1
        try:
            while left:
                if len(data) > MAX_CONFIG:
                    raise DeviceError("the installed config is too large")
                request = struct.pack("<BII", CONFIG, len(data), CONFIG_PART)
                reply = self._exchange(0, 0x4F, NEEDS_REPLY, request, MODULES[product].firmware, tries=2)[1]
                part, left = parse_config_part(reply)
                data += part
            config = firmware.parse_installed(data)
        except (DeviceError, firmware.FirmwareError) as e:
            log.add("usb", f"cannot read the installed config: {e}")
            return None
        log.add("usb", f"installed is {config.version} for {config.product}, anti-rollback level {config.rollback}")
        return config


class Listener(Device):
    """Keeps what a device sends on its own and never answers it."""

    def __init__(self, transport):
        super().__init__(transport)
        self.pushed = []

    def _pushed(self, packet):
        self.pushed.append(packet)

    def listen(self, seconds):
        """Read the device's identity, then only read for this long."""
        info = self.info()
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            for packet in self._receive(min(left, 0.5)):
                if not packet.is_reply:
                    self._pushed(packet)
        return info, self.pushed


def _open(port):
    log.add("usb", f"opening {port.name}, product {port.product:#06x}")
    try:
        return port.open()
    except StuckError:
        log.add("usb", f"{port.name} answers nothing, resetting its USB link")
        return reset_stuck(port).open()


def read_connected():
    """Return the first connected device that answers, or None when nothing is connected."""
    return use_connected(Device, Device.info)


def listen_connected(seconds):
    """Return (info, pushed packets) of the first device that answers, or None."""
    return use_connected(Listener, lambda device: device.listen(seconds))


def reopen_connected():
    """Open the connected devices one after another, leaving out those that can't be opened yet."""
    for port in find_ports():
        with contextlib.suppress(TransportError):
            yield port.open()


def use_connected(kind, action, name=None):
    """Run action with the first device it works for, or only with the port of that name."""
    ports = [port for port in find_ports() if name in (None, port.name)]
    if not ports:
        log.add("usb", "no DJI device found")
    errors = []
    for port in ports:
        try:
            transport = _open(port)
            device = kind(transport)
        except TransportError as e:
            errors.append(f"{port.name}: {e}")
            continue
        device.port = getattr(transport, "name", port.name)
        try:
            return action(device)
        except (DeviceError, TransportError) as e:
            errors.append(f"{port.name}: {e}")
        finally:
            device.close()
    if errors:
        raise DeviceError("; ".join(errors))
    return None
