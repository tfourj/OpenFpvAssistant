"""Pretend goggles and a pretend activation server for tests and --demo. Nothing here is a real device."""

import base64
import hashlib
import hmac
import json
import os
import socket
import struct
import tarfile
from io import BytesIO
from urllib.parse import parse_qs

from . import activation
from .duml import IS_REPLY, Address, Decoder, Packet
from .tcp import GOGGLES_IP
from .transport import TransportError

ANY = Address(0x1F)
SYSTEM = Address(0x1C, 5)
ACTIVATION = Address(0x1C, 4)
PACKAGE = Address(0x0F, 2)
PC = Address(0x0A, 1)
# Real goggles send their request to this address and leave the nonce empty.
PC_BROADCAST = Address(0x0A, 0)
NONCE = b"\0" * 16
BLOCK_MODULES = (4, 5)
REFUSED = b"\xe0"
BATTERY_LOW = b"\xcc"
UPDATE_NAME = "update.tar"
FTP_LOGIN = "demo", "demo password"

# Made up. DJI's keys and the inside of its blocks are not known here.
SERVER_KEY = b"demo server key"
BLOCK_KEY = b"demo block key"


def _seal(block):
    """Turn a block from the goggles into the one the pretend server answers with."""
    body = b"\x37" + block[1:-16]
    return body + hmac.new(BLOCK_KEY, body, hashlib.sha256).digest()[:16]


class SimulatedGoggles:
    # Real goggles want no replies to what they push.
    push_flags = 0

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
        self.version = 0x0A004311
        self.battery_low = False
        # Percentages to report, then the reason the update ends with.
        self.update_plan = [(3, 0), (3, 40), (3, 80), (4, 1)]
        self.update_state = "idle"
        self.update_file = None
        self.update_size = 0
        self.restarted = False
        self.reporting = False
        if not activated:
            self.ask()

    def ask(self):
        """Ask for activation. Real goggles do this every second."""
        serial = bytes([len(self.serial)]) + self.serial.ljust(32, b"\0")
        self._push(b"\x33\x33\0\0\0" + NONCE + b"\1" + serial, PC_BROADCAST)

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

    def _push(self, payload, receiver=PC):
        self._pushes += 1
        self._replies.append(Packet(ACTIVATION, receiver, self._pushes, self.push_flags, 0, 0x32, payload).pack())

    def _answer(self, packet):
        command = (packet.command_set, packet.command)
        if command == (0, 0x01) and packet.receiver in (ANY, SYSTEM):
            # Like the real ones, only the system module knows its version.
            version = self.version if packet.receiver == SYSTEM else 0
            head = b"\0\x12" + self.board.ljust(16, b"\0")
            return head + struct.pack("<IIIB", version, version, 0xC0000001, 0)
        if command == (0, 0x4F) and packet.receiver == PACKAGE and packet.payload == b"\4" + b"\0" * 4 + b"\xff" * 4:
            return (b"\0" + struct.pack("<II", 4, 0) + bytes([0, 7, 0, 1])).ljust(129, b"\0")
        if command == (0, 0x32) and packet.receiver == ACTIVATION and packet.payload:
            return self._answer_activation(packet.payload)
        if packet.command_set == 0 and packet.receiver == SYSTEM and packet.payload:
            return self._answer_update(packet.command, packet.payload)
        return REFUSED

    def _answer_update(self, command, payload):
        if command == 0x07 and len(payload) == 9 and self.update_state != "installing":
            if self.battery_low:
                return BATTERY_LOW
            self.update_state, self.update_file = "entered", None
            return b"\0\2\0"
        if command == 0x08 and len(payload) == 13 and self.update_state == "entered":
            self.update_size, flags = struct.unpack_from("<I6xH", payload, 1)
            if flags != 0x0402:
                return REFUSED
            self.update_state = "waiting"
            return b"\0" + socket.inet_aton(GOGGLES_IP) + b"\0\0" + UPDATE_NAME.encode().ljust(64, b"\0")
        if command == 0x0A and self.update_state == "waiting":
            file = self.update_file or b""
            if len(file) != self.update_size or payload != b"\0" + hashlib.md5(file).digest():
                return REFUSED
            self.update_state = "installing"
            self.reporting = True
            return b"\0"
        if command == 0x41 and payload == b"\4":
            self.reporting = False
            return b"\0"
        if command == 0x0B and len(payload) == 14:
            self.restarted = True
            self.update_state = "idle"
            return b"\0"
        return REFUSED

    def _report(self):
        """Queue the next progress report. The last one repeats until the computer stops the reports."""
        stage, value = self.update_plan.pop(0) if len(self.update_plan) > 1 else self.update_plan[0]
        failed = stage == 4 and value != 1
        percent = 100 if stage == 4 else value
        payload = bytes([stage, value, 1, SYSTEM.pack(), 1, 0, 0, 0, 0, 0x37 if failed else 1, percent])
        if stage == 4 and not failed:
            self.version = self._packed_version()
        self._pushes += 1
        self._replies.append(Packet(SYSTEM, PC, self._pushes, 0, 0, 0x42, payload).pack())

    def _packed_version(self):
        """Take the new version from the file name of the goggles' own module."""
        with tarfile.open(fileobj=BytesIO(self.update_file)) as tar:
            names = [name for name in tar.getnames() if "_2805_v" in name]
        if not names:
            return self.version
        parts = names[0].split("_2805_v")[1].split("_")[0].split(".")
        return int.from_bytes(bytes(int(part) for part in parts), "big")

    def _answer_activation(self, payload):
        if payload[0] == 0x31:
            head = bytes([int(self.activated)]) + b"\0" * 17
            return b"\0" + head + bytes([len(self.serial)]) + self.serial
        if payload[0] == activation.USER_INFO:
            return self._accept_user(payload)
        return self._accept_block(payload)

    def _accept_user(self, payload):
        serial = self.serial.ljust(32, b"\0")
        head = b"\x35\x35\0\0\0" + bytes([len(self.serial)]) + serial + NONCE
        if self.activated or len(payload) != 135 or payload[:54] != head or not payload[86]:
            return REFUSED
        for module in BLOCK_MODULES:
            start = b"\x36\x36\0\0\0" + bytes([len(self.serial)]) + serial + bytes([module])
            block = (start + payload[54:58]).ljust(105, b"\0") + payload[86:119]
            self._blocks[module] = block.ljust(activation.BLOCK_SIZE, b"\0")
        return b"\0"

    def _accept_block(self, payload):
        for module, block in self._blocks.items():
            if payload == _seal(block):
                self._written.add(module)
                self.activated = self._written == set(BLOCK_MODULES)
                return b"\0"
        return REFUSED

    def read(self, timeout):
        if not self._replies and self.reporting:
            self._report()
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


def write_version(folder, product="zv902"):
    """Write a made-up firmware version, laid out like a downloaded one."""
    files = {
        f"{product}_2805_v10.00.69.07_20261217.pro.fw.sig": b"demo system" * 20_000,
        f"{product}_1403_v48.00.00.84_20260114.pro.fw.sig": b"demo" * 100,
    }
    modules = ""
    for name, data in files.items():
        with open(os.path.join(folder, name), "wb") as f:
            f.write(data)
        part, version = name.split("_")[1:3]
        md5 = hashlib.md5(data).hexdigest()
        modules += f'<module id="{part}" version="{version[1:]}" size="{len(data)}" md5="{md5}">{name}</module>'
    release = f'<release version="01.00.1700">{modules}</release>'
    body = f'<dji><device id="{product}"><firmware>{release}</firmware></device></dji>'.encode()
    raw = bytearray(0xE0) + body
    raw[:4] = b"IM*H"
    struct.pack_into("<5I", raw, 8, len(raw), 0, 0xE0, 0, len(body))
    with open(os.path.join(folder, f"{product}.cfg.sig"), "wb") as f:
        f.write(raw)


class SimulatedNetwork:
    """The FTP server of the pretend goggles, with the replies the real program has."""

    DATA_PORT = 40001

    def __init__(self, goggles, login=FTP_LOGIN):
        self.goggles = goggles
        self.login = login
        # Bytes after which the cable is pulled, None for never.
        self.break_after = None
        self.connections = 0

    def connect(self, port, timeout=5.0):
        self.connections += 1
        if port == 21:
            self._control = _FtpControl(self)
            return self._control
        if port == self.DATA_PORT and self._control.passive:
            self._control.data = _FtpData(self)
            return self._control.data
        raise TransportError(f"port {port} of the goggles refused the connection")


class _FtpData:
    def __init__(self, network):
        self._network = network
        self.received = bytearray()
        self.closed = False

    def send(self, data):
        self.received += data
        limit = self._network.break_after
        if limit is not None and len(self.received) > limit:
            raise TransportError("USB network write failed: no such device")

    def close(self):
        self.closed = True


class _FtpControl:
    def __init__(self, network):
        self._network = network
        self._replies = [b"220 Hello!\r\n"]
        self._user = None
        self._logged_in = False
        self._name = None
        self.passive = False
        self.data = None

    def send(self, data):
        command, _, value = data.decode().rstrip("\r\n").partition(" ")
        self._replies.append(self._answer(command, value).encode() + b"\r\n")

    def _answer(self, command, value):
        if command == "USER":
            self._user = value
            return "331 Please specify password"
        if command == "PASS":
            self._logged_in = (self._user, value) == self._network.login
            return "230 OK" if self._logged_in else "530 Login failed"
        if not self._logged_in:
            return "530 Login with USER and PASS"
        if command == "TYPE":
            return "200 OK"
        if command == "PASV":
            self.passive = True
            port = SimulatedNetwork.DATA_PORT
            return f"227 PASV ok ({GOGGLES_IP.replace('.', ',')},{port >> 8},{port & 0xFF})"
        if command == "STOR" and self.data:
            self._name = value
            return "150 Ready"
        return "502 Invalid command"

    def receive(self, timeout=5.0):
        if not self._replies and self._name and self.data.closed:
            if self._name == UPDATE_NAME:
                self._network.goggles.update_file = bytes(self.data.received)
            self._name = None
            self._replies.append(b"226 OK\r\n")
        if not self._replies:
            raise TransportError("the goggles sent nothing in time")
        return self._replies.pop(0)

    def close(self):
        pass
