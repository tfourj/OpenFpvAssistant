"""Pretend goggles and a pretend activation server for tests and --demo. Nothing here is a real device."""

import base64
import hashlib
import hmac
import io
import json
import os
import struct
import tarfile
import time
from urllib.parse import parse_qs

from . import activation
from .duml import IS_REPLY, Address, Decoder, Packet
from .transport import TransportError

ANY = Address(0x1F)
SYSTEM = Address(0x1C, 5)
AIR_UNIT = Address(8, 2)
AIR_UNIT_ACTIVATION = Address(8, 4)
AIR_UNIT_RESTART = Address(8, 1)
ACTIVATION = Address(0x1C, 4)
PACKAGE = Address(0x0F, 2)
PC = Address(0x0A, 1)
# Real goggles send their request to this address and leave the nonce empty.
PC_BROADCAST = Address(0x0A, 0)
NONCE = b"\0" * 16
BLOCK_MODULES = (4, 5)
REFUSED = b"\xe0"
BATTERY_LOW = b"\xcc"
STARTED = b"\6"
NO_CONFIG = b"\xcf"
SIMPLE_STARTED = b"\xf7"
# The ways to send an update: as packets or as one tar in slow packets.
PACKETS, SLOW = 2, 4
SLOW_SIZE = 1000
BLOCK_SIZE = 900
WINDOW = 64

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
        # Whether it was told to restart, as Assistant does with an Air Unit after its activation.
        self.told_to_restart = False
        self.serial = serial
        self.board = board
        self.is_air_unit = board.startswith((b"za530 ", b"za5305 "))
        self._updater = AIR_UNIT if self.is_air_unit else SYSTEM
        self._activation = AIR_UNIT_ACTIVATION if self.is_air_unit else ACTIVATION
        self.received = []
        self._decoder = Decoder()
        self._replies = []
        self._pushes = 0
        self._blocks = {}
        self._written = set()
        self.version = 0x0A004311
        # The signed config of the installed version. New goggles may have none.
        self.config = None
        self.battery_low = False
        # Percentages to report, then the reason the update ends with.
        self.update_plan = [(3, 0), (3, 40), (3, 80), (4, 1)]
        self.update_state = "idle"
        self.update_size = 0
        self.update_files = {}
        # Which ways the reply to Assistant's request names. An Air Unit that names none only knows the simple way.
        self.ways = SLOW if self.is_air_unit else PACKETS
        self._way = 0
        # The simple way sends no config, so the version an Air Unit has after the update is set here.
        self.slow_data = bytearray()
        self.slow_newest = -1
        self.simple_version = None
        # Tells for every arriving block if it gets lost, and after how many the cable is pulled.
        self.lose = lambda number: False
        self.blocks_left = None
        self.report_every = 0.1
        # They only report about blocks if the start of a file asks for it.
        self.can_report = True
        self._reports_blocks = False
        self._file = None
        self._next_report = 0.0
        self.updated = False
        # After how many progress reports they restart, which ends the USB connection.
        self.restart_after = None
        self.restarts = 0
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
            if (packet.command_set, packet.command, packet.payload[:1]) == (0, 0x2A, b"\4"):
                self._store(packet.payload)
                continue
            if self.is_air_unit and (packet.command_set, packet.command) == (0, 0x09):
                self._store_slow(packet)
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
        self._replies.append(Packet(self._activation, receiver, self._pushes, self.push_flags, 0, 0x32, payload).pack())

    def _answer(self, packet):
        command = (packet.command_set, packet.command)
        if command == (0, 0x01) and packet.receiver in (ANY, self._updater):
            # Like the real ones, only the system module knows its version.
            version = self.version if packet.receiver == self._updater else 0
            head = b"\0\x12" + self.board.ljust(16, b"\0")
            return head + struct.pack("<IIIB", version, version, 0xC0000001, 0)
        if command == (0, 0x4F) and packet.receiver == PACKAGE and packet.payload == b"\4" + b"\0" * 4 + b"\xff" * 4:
            return (b"\0" + struct.pack("<II", 4, 0) + bytes([0, 7, 0, 1])).ljust(129, b"\0")
        if command == (0, 0x4F) and packet.receiver == self._updater and packet.payload[:1] == b"\1":
            return self._answer_config(*struct.unpack("<II", packet.payload[1:]))
        if command == (0, 0x32) and packet.receiver == self._activation and packet.payload:
            return self._answer_activation(packet.payload)
        if self.is_air_unit and (*command, packet.receiver) == (0, 0x0B, AIR_UNIT_RESTART):
            self.told_to_restart = packet.payload == bytes(14)
            return b"\0" if self.told_to_restart else REFUSED
        if packet.command_set == 0 and packet.receiver == self._updater and packet.payload:
            if self.is_air_unit and not self.ways and packet.command != 0x41:
                return self._answer_simple_update(packet.command, packet.payload)
            return self._answer_update(packet.command, packet.payload)
        return REFUSED

    def _answer_config(self, start, size):
        """Send a part of the installed config, at most 256 bytes like a Goggles 3."""
        if self.config is None:
            return NO_CONFIG + bytes(8)
        part = self.config[start:start + min(size, 256)]
        return b"\0" + struct.pack("<II", len(part), len(self.config) - start - len(part)) + part

    def _answer_update(self, command, payload):
        if command == 0x83 and payload == b"\4" and self.update_state != "installing":
            if self.battery_low:
                return BATTERY_LOW
            self.update_state, self.update_files, self._file = "entered", {}, None
            return bytes([0, self.ways, 0])
        if command == 0x84 and len(payload) == 12 and self.update_state == "entered":
            self.update_size, chosen, package_type = struct.unpack_from("<QHB", payload, 1)
            if payload[0] or not chosen & self.ways or package_type != 1:
                return REFUSED
            self.update_state, self._way, self.slow_data, self.slow_newest = "waiting", chosen, bytearray(), -1
            return b"\0" + struct.pack("<H", SLOW_SIZE) if chosen == SLOW else b"\0"
        if command == 0x2A and self.update_state == "waiting" and self._way == PACKETS:
            return self._start_file(payload) if payload[0] == 1 else self._end_file(payload)
        if command == 0x85 and self.update_state == "waiting":
            # Real ones may not check the size. The first file has to be the config, which names the others.
            if self._way == SLOW:
                self.update_files = _unpack(self.slow_data)
            names = list(self.update_files)
            if payload != bytes(16) or sum(map(len, self.update_files.values())) != self.update_size:
                return REFUSED
            if not names or not names[0].endswith(".cfg.sig"):
                return REFUSED
            self.update_state = "installing"
            self.reporting = True
            return STARTED
        if command == 0x41 and payload == b"\4":
            self.reporting = False
            self.updated = self.update_plan == [(4, 1)]
            self.update_state = "idle"
            return b"\0"
        return REFUSED

    def _answer_simple_update(self, command, payload):
        """Like the updater of the Goggles 3 with one module, in mode 0."""
        if command == 0x83 and payload == b"\0\0" and self.update_state != "installing":
            if self.battery_low:
                return BATTERY_LOW
            self.update_state = "entered"
            return b"\0\6\0"
        if command == 0x84 and len(payload) == 12 and self.update_state == "entered":
            self.update_size, chosen, package_type = struct.unpack_from("<QHB", payload, 1)
            if (chosen, package_type) != (4, 0):
                return REFUSED
            self.update_state, self.slow_data, self.slow_newest = "waiting", bytearray(), -1
            return b"\0"
        if command == 0x0A and self.update_state == "waiting":
            if payload != b"\0" + hashlib.md5(self.slow_data).digest():
                return REFUSED
            self.update_state, self.reporting = "installing", True
            if self.simple_version is not None:
                self.version = self.simple_version
            return SIMPLE_STARTED
        return REFUSED

    def _store_slow(self, packet):
        """Keep a block if it follows the newest one. Others are answered with the newest one."""
        if self.blocks_left == 0:
            raise TransportError("USB write failed: no such device")
        if self.blocks_left is not None:
            self.blocks_left -= 1
        number, size = struct.unpack_from("<IH", packet.payload, 1)
        if self.lose(number) or self.update_state != "waiting":
            return
        code = 0
        if number == self.slow_newest and not packet.flags & 0x60:
            return
        if len(packet.payload) != size + 7:
            code = 0xED
        elif number != self.slow_newest + 1:
            code = 0xF0
        elif not self.ways and len(self.slow_data) >= self.update_size and size:
            code = 0xF1
        else:
            self.slow_data += packet.payload[7:]
            self.slow_newest = number
        if code or packet.flags & 0x60:
            reply = struct.pack("<Bi", code, self.slow_newest)
            sequence = packet.sequence
            self._replies.append(Packet(packet.receiver, packet.sender, sequence, IS_REPLY, 0, 0x09, reply).pack())

    def _start_file(self, payload):
        size, length = struct.unpack_from("<IB", payload, 1)
        name, option = payload[6:6 + length], payload[6 + length:]
        if name[-1:] != b"\0" or len(option) < 2 or len(option) != 2 + option[1]:
            return REFUSED
        self._reports_blocks = self.can_report and bool(option[1] and option[2] & 1)
        self._file = _IncomingFile(name[:-1].decode(), size)
        return struct.pack("<BHHBB", 0, BLOCK_SIZE, WINDOW, 1, self._reports_blocks)

    def _store(self, payload):
        if self.blocks_left == 0:
            raise TransportError("USB write failed: no such device")
        if self.blocks_left is not None:
            self.blocks_left -= 1
        number = struct.unpack_from("<I", payload, 1)[0]
        if self._file and not self.lose(number):
            self._file.store(number, payload[5:])

    def _end_file(self, payload):
        file = self._file
        if not file or file.missing or payload != b"\3" + hashlib.md5(file.data).digest():
            return REFUSED
        if len(file.data) != file.size:
            return REFUSED
        self.update_files[file.name] = bytes(file.data)
        self._file = None
        return b"\0"

    def _report_file(self):
        """Tell how far the file got, as real ones do ten times a second."""
        self._next_report = time.monotonic() + self.report_every
        self._pushes = self._pushes % 0xFFFF + 1
        payload = self._file.report()
        self._replies.append(Packet(self._updater, PC, self._pushes, IS_REPLY, 0, 0x2A, payload).pack())

    def _report(self):
        """Queue the next progress report. The last one repeats until the computer stops the reports."""
        stage, value = self.update_plan.pop(0) if len(self.update_plan) > 1 else self.update_plan[0]
        failed = stage == 4 and value != 1
        percent = 100 if stage == 4 else value
        payload = bytes([stage, value, 1, self._updater.pack(), 1, 0, 0, 0, 0, 0x37 if failed else 1, percent])
        if stage == 4 and not failed and self.update_files:
            self.version = self._packed_version()
            self.config = next(data for name, data in self.update_files.items() if name.endswith(".cfg.sig"))
        self._pushes += 1
        self._replies.append(Packet(self._updater, PC, self._pushes, 0, 0, 0x42, payload).pack())

    def _packed_version(self):
        """Take the new version from the file name of the goggles' own module."""
        module = f"_{self._updater.kind:02d}{self._updater.index:02d}_v"
        names = [name for name in self.update_files if module in name]
        if not names:
            return self.version
        parts = names[0].split(module)[1].split("_")[0].split(".")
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
        if not self._replies and self._file and self._reports_blocks:
            wait = self._next_report - time.monotonic()
            if wait > timeout:
                time.sleep(timeout)
                return b""
            time.sleep(max(0.0, wait))
            self._report_file()
        if not self._replies and self.reporting and self.restart_after is not None:
            self.restart_after -= 1
            if self.restart_after < 0:
                self.restart_after = None
                self.restarts += 1
                raise TransportError("USB read failed: no such device")
        if not self._replies and self.reporting:
            self._report()
        return self._replies.pop(0) if self._replies else b""

    def close(self):
        pass


def _unpack(data):
    """Return the files in a tar by name, none if it is damaged."""
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
            return {entry.name: tar.extractfile(entry).read() for entry in tar if entry.isfile()}
    except tarfile.TarError:
        return {}


class _IncomingFile:
    """Keeps blocks like the real ones: in order, with room for one window after the first missing block."""

    def __init__(self, name, size):
        self.name, self.size = name, size
        self.data = bytearray()
        self.newest = -1
        self.missing = set()
        self.failed = False
        self._waiting = {}

    def store(self, number, data):
        last, short = divmod(self.size - 1, BLOCK_SIZE)
        following = len(self.data) // BLOCK_SIZE
        if number > last or len(data) != (short + 1 if number == last else BLOCK_SIZE):
            self.failed = True
        elif len(self.data) < self.size and number >= following + WINDOW:
            self.failed = True
        elif number > self.newest or number in self.missing:
            self.missing.update(range(self.newest + 1, number))
            self.missing.discard(number)
            self.newest = max(self.newest, number)
            self._waiting[number] = data
            while following in self._waiting:
                self.data += self._waiting.pop(following)
                following += 1

    def report(self):
        gaps = []
        for number in sorted(self.missing):
            if gaps and sum(gaps[-1]) == number:
                gaps[-1][1] += 1
            else:
                gaps.append([number, 1])
        gaps = b"".join(struct.pack("<II", *gap) for gap in gaps[:100])
        return struct.pack("<Bi", int(self.failed), self.newest) + gaps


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


AIR_UNIT_FILES = {
    "za530": "za530_0802_v10.00.18.08_20261216.ar1.pro.fw.sig",
    "za5305": "za5305_0802_v10.00.17.24_20261211.ar2.pro.fw.sig",
}


def make_module(name, data):
    """Return the config entry of a module file."""
    part, version = name.split("_")[1:3]
    md5 = hashlib.md5(data).hexdigest()
    return f'<module id="{part}" version="{version[1:]}" size="{len(data)}" md5="{md5}">{name}</module>'


def make_config(product, version, rollback=0, modules=""):
    """Return a made-up config, laid out like DJI's signed ones."""
    release = f'<release version="{version}" antirollback="{rollback}">{modules}</release>'
    body = f'<dji><device id="{product}"><firmware>{release}</firmware></device></dji>'.encode()
    raw = bytearray(0xE0) + body
    raw[:4] = b"IM*H"
    struct.pack_into("<5I", raw, 8, len(raw), 0, 0xE0, 0, len(body))
    return bytes(raw)


DEMO_MODULES = {
    "zv300": "zv300_2805_v10.00.59.41_20260325.ar0.pro.fw.sig",
    "zv902": "zv902_2805_v10.00.67.17_20261019.ar0.pro.fw.sig",
    "za530": "za530_0802_v10.00.16.02_20260325.ar0.pro.fw.sig",
    "za5305": "za5305_0802_v10.00.16.20_20260313.ar2.pro.fw.sig",
}


def make_demo(product, activated=False):
    """Return a pretend device with firmware installed."""
    board = f"{product} Ver.A" if product in AIR_UNIT_FILES else f"{product} gl Ver.A"
    device = SimulatedGoggles(activated, board=board.encode())
    name = DEMO_MODULES[product]
    version = name.split("_")[2][1:]
    device.version = int.from_bytes(bytes(int(part) for part in version.split(".")), "big")
    device.config = make_config(product, "01.00.0900", modules=make_module(name, b"demo"))
    return device


def write_version(folder, product="zv902", rollback=0, version="01.00.1700"):
    """Write a made-up firmware version, laid out like a downloaded one."""
    files = {AIR_UNIT_FILES[product]: b"demo system" * 20_000} if product in AIR_UNIT_FILES else {
        f"{product}_2805_v10.00.69.07_20261217.pro.fw.sig": b"demo system" * 20_000,
        f"{product}_1403_v48.00.00.84_20260114.pro.fw.sig": b"demo" * 100,
    }
    modules = ""
    for name, data in files.items():
        with open(os.path.join(folder, name), "wb") as f:
            f.write(data)
        modules += make_module(name, data)
    with open(os.path.join(folder, f"{product}.cfg.sig"), "wb") as f:
        f.write(make_config(product, version, rollback, modules))
