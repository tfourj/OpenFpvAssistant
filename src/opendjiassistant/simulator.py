"""A pretend pair of goggles for tests and --demo. Nothing here is a real device."""

import struct

from .duml import IS_REPLY, Address, Decoder, Packet

ANY = Address(0x1F)
SYSTEM = Address(0x1C, 5)
ACTIVATION = Address(0x1C, 4)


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
                packet.receiver, packet.sender, packet.sequence, IS_REPLY | packet.flags,
                packet.command_set, packet.command, payload,
            )
            self._replies.append(reply.pack())

    def _answer(self, packet):
        command = (packet.command_set, packet.command)
        if command == (0, 0x01) and packet.receiver in (ANY, SYSTEM):
            # Like the real ones, only the system module knows its version.
            version = 0x0A004311 if packet.receiver == SYSTEM else 0
            head = b"\0\x12" + b"zv902 gl Ver.A".ljust(16, b"\0")
            return head + struct.pack("<IIIB", version, version, 0xC0000001, 0)
        if command == (0, 0x32) and packet.receiver == ACTIVATION:
            head = bytes([int(self.activated)]) + b"\0" * 17
            return b"\0" + head + bytes([len(self.serial)]) + self.serial
        return b"\xe0"

    def read(self, timeout):
        return self._replies.pop(0) if self._replies else b""

    def close(self):
        pass
