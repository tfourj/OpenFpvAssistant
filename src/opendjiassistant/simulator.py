"""A pretend pair of goggles for tests and --demo. Nothing here is a real device."""

import struct

from .duml import IS_REPLY, Address, Decoder, Packet

BOARD = Address(0x1C)


class SimulatedGoggles:
    def __init__(self, activated=True, serial=b"DEMO0000000000"):
        self.activated = activated
        self.serial = serial
        self.received = []
        self._decoder = Decoder()
        self._replies = []

    def write(self, data):
        for packet in self._decoder.feed(data):
            self.received.append(packet)
            payload = self._answer(packet)
            reply = Packet(
                BOARD, packet.sender, packet.sequence, IS_REPLY,
                packet.command_set, packet.command, payload,
            )
            self._replies.append(reply.pack())

    def _answer(self, packet):
        if (packet.command_set, packet.command) == (0, 0x01):
            versions = struct.pack("<III", 0x01000000, 0x0A004311, 0)
            return b"\0\0" + b"zv902_gl ver.A".ljust(16, b"\0") + versions
        if (packet.command_set, packet.command) == (0, 0x32):
            head = bytes([int(self.activated)]) + b"\0" * 17
            return b"\0" + head + bytes([len(self.serial)]) + self.serial
        return b"\xe0"

    def read(self, timeout):
        return self._replies.pop(0) if self._replies else b""

    def close(self):
        pass
