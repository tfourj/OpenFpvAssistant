"""Runs an activation, or only its first part, which ends before anything is signed."""

import contextlib
import time

from . import activation
from .activation import ActivationError
from .activation_server import ActivationServer
from .device import MODULES, PC, Device, DeviceError
from .duml import IS_REPLY, MAX_LENGTH, NEEDS_REPLY, OVERHEAD, Address, Packet
from .simulator import SimulatedGoggles, SimulatedServer
from .transport import BulkTransport, SerialTransport, TransportError
from .usb0 import Usb0Transport

COMMAND = (0x00, 0x32, NEEDS_REPLY | 2)
# Assistant restarts these after an activation, with an empty request to this module.
RESTARTED = ("za530", "za5305")
RESTART, RESTART_MODULE, RESTART_SIZE = 0x0B, Address(8, 1), 14


class BlockReader(Device):
    """Sends the device one user ID and reads the blocks it answers with. It cannot write blocks back."""

    def __init__(self, transport, wait=15.0, quiet=3.0):
        super().__init__(transport)
        self._wait_time = wait
        self._quiet_time = quiet
        self._request = None
        self._blocks = {}
        self.unknown = []

    def _pushed(self, packet):
        """Keep requests and blocks. Return whether the packet was one of them."""
        if (packet.command_set, packet.command) != COMMAND[:2]:
            return False
        try:
            if packet.payload[:1] == bytes([activation.REQUEST]):
                self._request = activation.parse_request(packet.payload)
            else:
                self._blocks[activation.block_module(packet.payload)] = packet
        except ValueError:
            self.unknown.append(packet)
            return False
        return True

    def _listen(self, seconds, done):
        """Read pushes until done() is true or this much time has passed."""
        end = time.monotonic() + seconds
        while not done() and (left := end - time.monotonic()) > 0:
            for packet in self._receive(min(left, 0.1)):
                if not packet.is_reply:
                    self._pushed(packet)

    def check(self):
        """Return the device info if this device can be activated. This only reads."""
        info = self.info()
        if info.activated is None:
            raise DeviceError("cannot read the activation status")
        if info.activated:
            raise DeviceError("the device is already activated")
        if info.product not in activation.PRODUCT_TYPES or info.firmware is None:
            raise DeviceError(f"activation is not known for {info.product}")
        return info

    def read_blocks(self, user_id, progress=lambda text: None):
        """Return the device info, the time that was sent and the block packets by module."""
        activation.check_user_id(user_id)
        info = self.check()

        progress("Waiting for the device to ask for activation")
        self._listen(self._wait_time, lambda: self._request)
        if not self._request:
            raise DeviceError("the device did not ask for activation")

        progress("Sending the user ID")
        # Blocks from an earlier attempt belong to another user ID or time.
        self._blocks.clear()
        now = int(time.time())
        message = activation.build_user_info(self._request, user_id, now)
        self._exchange(*COMMAND, message, MODULES[info.product].activation, timeout=3.0, tries=1)
        progress("Waiting for the device to answer")
        # The N3 needs more than a second. Other modules can follow the first block.
        self._listen(self._wait_time, lambda: self._blocks)
        if self._blocks:
            self._listen(self._quiet_time, lambda: False)
        return info, now, dict(sorted(self._blocks.items()))


class Activator(BlockReader):
    def __init__(self, transport, server, wait=15.0, quiet=3.0):
        # Pretend goggles must never reach DJI, and real ones must never get blocks from a pretend server.
        if type(transport) is SimulatedGoggles:
            allowed = type(server) is SimulatedServer or type(server) is ActivationServer and not server.is_dji
        else:
            real = type(transport) in (BulkTransport, SerialTransport, Usb0Transport)
            allowed = real and type(server) is ActivationServer and server.is_dji
        if not allowed:
            raise TypeError("real devices need DJI's server and pretend ones a pretend one")
        super().__init__(transport, wait, quiet)
        self._server = server

    def _pushed(self, packet):
        known = super()._pushed(packet)
        if known and packet.flags & NEEDS_REPLY:
            reply = Packet(
                PC, packet.sender, packet.sequence, IS_REPLY | packet.flags & 0x0F, *COMMAND[:2], b"\0",
            )
            self._send(reply)
        return known

    def activate(self, user_id, progress=lambda text: None, serial=None, package=None, keep=lambda reply: None):
        """Activate the device. With a serial number, any other device is refused.

        package is the installed release and is read when missing. keep gets the server's
        reply before anything is written.
        """
        activation.check_user_id(user_id)
        info = self.check()
        if serial is not None and info.serial != serial:
            raise DeviceError("this is not the device that was confirmed")
        package = package or self.package(info.product)
        info, now, packets = self.read_blocks(user_id, progress)
        if not packets:
            raise ActivationError(1)
        module = MODULES[info.product].activation

        progress(f"Asking the server to sign {len(packets)} blocks")
        blocks = [packet.payload for packet in packets.values()]
        data = activation.build_server_data(blocks, user_id, info.product, package, now)
        reply = self._server.post(*activation.build_server_request(data, self._server.key))
        signed = activation.parse_server_reply(reply)
        keep(reply)
        if any(len(block) > MAX_LENGTH - OVERHEAD for block in signed):
            raise ActivationError(4)

        for number, block in enumerate(signed, 1):
            progress(f"Writing block {number} of {len(signed)}")
            try:
                self._exchange(*COMMAND, block, module, timeout=5.0, tries=1)
            except DeviceError as e:
                raise ActivationError(5, str(e))
        result = self.info()
        if info.product in RESTARTED:
            progress("Restarting the device")
            self._restart()
        if not result.activated:
            raise DeviceError("every block was accepted, but the device still reports not activated")
        return result

    def _restart(self):
        # The activation is done already, so a missing reply does not matter.
        with contextlib.suppress(DeviceError, TransportError):
            self._exchange(0, RESTART, NEEDS_REPLY, bytes(RESTART_SIZE), RESTART_MODULE, timeout=0.2, tries=10)
