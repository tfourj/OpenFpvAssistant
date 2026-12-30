"""Pretend goggles and a pretend activation server for tests and --demo. Nothing here is a real device."""

import base64
import hashlib
import hmac
import json
import struct
from urllib.parse import parse_qs

from . import activation
from .duml import IS_REPLY, NEEDS_REPLY, Address, Decoder, Packet

ANY = Address(0x1F)
SYSTEM = Address(0x1C, 5)
ACTIVATION = Address(0x1C, 4)
PC = Address(0x0A, 1)
NONCE = bytes(range(16))
BLOCK_MODULES = (4, 5)
REFUSED = b"\xe0"

# Made up. DJI's keys and the inside of its blocks are not known here.
SERVER_KEY = b"demo server key"
BLOCK_KEY = b"demo block key"


def _seal(block):
    """Turn a block from the goggles into the one the pretend server answers with."""
    body = b"\x37" + block[1:-32]
    return body + hmac.new(BLOCK_KEY, body, hashlib.sha256).digest()


class SimulatedGoggles:
    def __init__(self, activated=True, serial=b"DEMO0000000000", board=b"zv902 gl Ver.A"):
        self.activated = activated
        self.serial = serial
        self.board = board
        self.received = []
        self._decoder = Decoder()
        self._replies = []
        self._pushes = 0
        self._blocks = {}
        self._written = set()
        if not activated:
            self._push(b"\x33" + b"\0" * 4 + NONCE + b"\1" + bytes([len(serial)]) + serial.ljust(32, b"\0"))

    def write(self, data):
        for packet in self._decoder.feed(data):
            self.received.append(packet)
            if packet.is_reply:
                continue
            payload, pushes = self._answer(packet), []
            if packet.command == 0x32 and payload == b"\0" and packet.payload[0] == activation.USER_INFO:
                pushes = self._blocks.values()
            reply = Packet(
                packet.receiver, packet.sender, packet.sequence, IS_REPLY | packet.flags,
                packet.command_set, packet.command, payload,
            )
            self._replies.append(reply.pack())
            for push in pushes:
                self._push(push)

    def _push(self, payload):
        self._pushes += 1
        self._replies.append(Packet(ACTIVATION, PC, self._pushes, NEEDS_REPLY | 2, 0, 0x32, payload).pack())

    def _answer(self, packet):
        command = (packet.command_set, packet.command)
        if command == (0, 0x01) and packet.receiver in (ANY, SYSTEM):
            # Like the real ones, only the system module knows its version.
            version = 0x0A004311 if packet.receiver == SYSTEM else 0
            head = b"\0\x12" + self.board.ljust(16, b"\0")
            return head + struct.pack("<IIIB", version, version, 0xC0000001, 0)
        if command == (0, 0x32) and packet.receiver == ACTIVATION and packet.payload:
            return self._answer_activation(packet.payload)
        return REFUSED

    def _answer_activation(self, payload):
        if payload[0] == 0x31:
            head = bytes([int(self.activated)]) + b"\0" * 17
            return b"\0" + head + bytes([len(self.serial)]) + self.serial
        if payload[0] == activation.USER_INFO:
            return self._accept_user(payload)
        return self._accept_block(payload)

    def _accept_user(self, payload):
        serial = self.serial.ljust(32, b"\0")
        head = bytes([activation.USER_INFO, len(self.serial)]) + serial + NONCE
        if self.activated or len(payload) != 131 or payload[:50] != head or not payload[82]:
            return REFUSED
        for module in BLOCK_MODULES:
            start = bytes([activation.VERIFY_INFO]) + b"\0" * 5 + serial + bytes([module])
            self._blocks[module] = (start + payload[34:54] + payload[82:131]).ljust(activation.BLOCK_SIZE, b"\0")
        return b"\0"

    def _accept_block(self, payload):
        for module, block in self._blocks.items():
            if payload == _seal(block):
                self._written.add(module)
                self.activated = self._written == set(BLOCK_MODULES)
                return b"\0"
        return REFUSED

    def read(self, timeout):
        return self._replies.pop(0) if self._replies else b""

    def close(self):
        pass


class SimulatedServer:
    """Checks a request the way DJI's server might, without any network."""

    key = SERVER_KEY

    def __init__(self, status=200):
        self.status = status
        self.received = []

    def post(self, body, headers):
        self.received.append((body, headers))
        data = parse_qs(body.decode(), strict_parsing=True)["data"][0]
        if headers.get("Signature") != activation.sign(f"data={data}", self.key):
            return json.dumps({"status": 403}).encode()
        if self.status != 200:
            return json.dumps({"status": self.status}).encode()
        device = activation.decode_message(activation.decode_message(base64.b64decode(data))[7][0])
        content = activation.encode_message((1, _seal(block)) for block in device[1])
        message = base64.b64encode(activation.encode_message([(1, 3), (7, content)])).decode()
        return json.dumps({"status": 200, "message": message}).encode()
