"""Runs an activation from start to finish. For now it only accepts simulated goggles and a server on this computer."""

import time

from . import activation
from .activation import ActivationError
from .activation_server import ActivationServer
from .device import MODULES, PC, Device, DeviceError
from .duml import IS_REPLY, MAX_LENGTH, NEEDS_REPLY, OVERHEAD, Packet
from .simulator import SimulatedGoggles, SimulatedServer

COMMAND = (0x00, 0x32, NEEDS_REPLY | 2)


class Activator(Device):
    def __init__(self, transport, server, wait=5.0, quiet=1.0):
        # An activation probably cannot be undone, so real goggles stay locked out until this is proven.
        if type(transport) is not SimulatedGoggles or type(server) not in (SimulatedServer, ActivationServer):
            raise TypeError("activation only works with simulated goggles and a simulated server")
        super().__init__(transport)
        self._server = server
        self._wait_time = wait
        self._quiet_time = quiet
        self._request = None
        self._blocks = {}

    def _pushed(self, packet):
        if (packet.command_set, packet.command) != COMMAND[:2]:
            return
        try:
            if packet.payload[:1] == bytes([activation.REQUEST]):
                self._request = activation.parse_request(packet.payload)
            else:
                self._blocks[activation.block_module(packet.payload)] = packet.payload
        except ValueError:
            return
        if packet.flags & NEEDS_REPLY:
            reply = Packet(
                PC, packet.sender, packet.sequence, IS_REPLY | packet.flags & 0x0F, *COMMAND[:2], b"\0",
            )
            self._transport.write(reply.pack())

    def _listen(self, seconds, done):
        """Read pushes until done() is true or nothing new came for this long."""
        end = time.monotonic() + seconds
        while not done() and (left := end - time.monotonic()) > 0:
            for packet in self._decoder.feed(self._transport.read(min(left, 0.1))):
                if not packet.is_reply:
                    self._pushed(packet)
                    end = time.monotonic() + seconds

    def activate(self, user_id, progress=lambda text: None):
        activation.check_user_id(user_id)
        info = self.info()
        if info.activated is None:
            raise DeviceError("cannot read the activation status")
        if info.activated:
            raise DeviceError("the goggles are already activated")
        if info.product not in activation.PRODUCT_TYPES or info.firmware is None:
            raise DeviceError(f"activation is not known for {info.product}")
        module = MODULES[info.product].activation

        progress("Waiting for the goggles to ask for activation")
        self._listen(self._wait_time, lambda: self._request)
        if not self._request:
            raise DeviceError("the goggles did not ask for activation")

        progress("Sending the user ID")
        # Blocks from an earlier attempt belong to another user ID or time.
        self._blocks.clear()
        now = int(time.time())
        self._exchange(*COMMAND, activation.build_user_info(self._request, user_id, now), module)
        self._listen(self._quiet_time, lambda: False)
        if not self._blocks:
            raise ActivationError(1)

        progress(f"Asking the server to sign {len(self._blocks)} blocks")
        blocks = [block for _, block in sorted(self._blocks.items())]
        data = activation.build_server_data(blocks, user_id, info.product, info.firmware, info.board, now)
        signed = activation.parse_server_reply(
            self._server.post(*activation.build_server_request(data, self._server.key)),
        )
        if any(len(block) > MAX_LENGTH - OVERHEAD for block in signed):
            raise ActivationError(4)

        for number, block in enumerate(signed, 1):
            progress(f"Writing block {number} of {len(signed)}")
            try:
                self._exchange(*COMMAND, block, module)
            except DeviceError as e:
                raise ActivationError(5, str(e))
        result = self.info()
        if not result.activated:
            raise DeviceError("every block was accepted, but the goggles still report not activated")
        return result
