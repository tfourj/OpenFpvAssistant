"""DUML packets, the format DJI devices use over USB. See docs/protocol.md."""

import struct
from dataclasses import dataclass

START = 0x55
VERSION = 1
OVERHEAD = 13
MAX_LENGTH = 0x3FF
NEEDS_REPLY = 0x40
IS_REPLY = 0x80


def _table(polynomial):
    table = []
    for value in range(256):
        for _ in range(8):
            value = value >> 1 ^ (polynomial if value & 1 else 0)
        table.append(value)
    return table


_CRC8 = _table(0x8C)
_CRC16 = _table(0x8408)


def crc8(data):
    crc = 0x77
    for byte in data:
        crc = _CRC8[crc ^ byte]
    return crc


def crc16(data):
    crc = 0x3692
    for byte in data:
        crc = crc >> 8 ^ _CRC16[(crc ^ byte) & 0xFF]
    return crc


@dataclass(frozen=True)
class Address:
    kind: int
    index: int = 0

    def pack(self):
        return self.kind & 0x1F | (self.index & 7) << 5

    @classmethod
    def unpack(cls, value):
        return cls(value & 0x1F, value >> 5)


@dataclass(frozen=True)
class Packet:
    sender: Address
    receiver: Address
    sequence: int
    flags: int
    command_set: int
    command: int
    payload: bytes = b""

    @property
    def is_reply(self):
        return bool(self.flags & IS_REPLY)

    def pack(self):
        length = OVERHEAD + len(self.payload)
        if length > MAX_LENGTH:
            raise ValueError("payload is too long for one packet")
        head = struct.pack("<BH", START, length | VERSION << 10)
        body = head + bytes((crc8(head), self.sender.pack(), self.receiver.pack()))
        body += struct.pack("<HBBB", self.sequence, self.flags, self.command_set, self.command)
        body += self.payload
        return body + struct.pack("<H", crc16(body))


class Decoder:
    """Finds valid packets in a byte stream and skips everything else."""

    def __init__(self):
        self._buffer = bytearray()

    def feed(self, data):
        self._buffer += data
        packets = []
        while True:
            start = self._buffer.find(START)
            if start < 0:
                self._buffer.clear()
                return packets
            del self._buffer[:start]
            if len(self._buffer) < 4:
                return packets
            field = struct.unpack_from("<H", self._buffer, 1)[0]
            length = field & MAX_LENGTH
            if field >> 10 != VERSION or length < OVERHEAD or crc8(self._buffer[:3]) != self._buffer[3]:
                del self._buffer[0]
                continue
            if len(self._buffer) < length:
                return packets
            raw = bytes(self._buffer[:length])
            if crc16(raw[:-2]) != struct.unpack_from("<H", raw, length - 2)[0]:
                del self._buffer[0]
                continue
            del self._buffer[:length]
            sequence, flags, command_set, command = struct.unpack_from("<HBBB", raw, 6)
            packets.append(Packet(
                Address.unpack(raw[4]), Address.unpack(raw[5]),
                sequence, flags, command_set, command, raw[11:-2],
            ))
