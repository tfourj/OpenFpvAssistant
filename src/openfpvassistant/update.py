"""Installs firmware on goggles and Air Units. Among real devices, only those in REAL_PRODUCTS are accepted."""

import contextlib
import os
import struct
import tarfile
import tempfile
import time
from dataclasses import dataclass, field

from . import firmware, log
from .device import MODULES, PC, Device, DeviceError
from .duml import MAX_LENGTH, NEEDS_REPLY, OVERHEAD, Decoder, Packet
from .simulator import SimulatedGoggles
from .transport import TransportError

ENTER, PREPARE, START, TRANSFER, CONTROL, STATUS = 0x83, 0x84, 0x85, 0x2A, 0x41, 0x42
# The slow way sends everything as one tar in slow packets.
SLOW_BLOCK = 0x09
# Assistant waits for the reply to every slow packet.
SLOW_WINDOW = 1
# The answer to a block that does not follow the newest one.
OUT_OF_ORDER = 0xF0
# Used if a device with one module refuses Assistant's way. The module is sent in slow packets, without the config.
SIMPLE_START, SIMPLE_STARTED = 0x0A, 0xF7
SIMPLE_PRODUCTS = ("za530", "za5305")
SIMPLE_SIZE, SIMPLE_WINDOW = 1000, 32
# What Assistant sends for a normal update. It uses 5 to force one.
MODE = 4
USE_FTP, USE_PACKETS, USE_SLOW = 1, 2, 4
# Package type 3 is one tar. All others are the signed config and then every module on its own.
ONE_TAR = 3
START_FILE, END_FILE, BLOCK = 1, 3, 4
# The action and the block number come before the data.
MAX_BLOCK = MAX_LENGTH - OVERHEAD - 5
MAX_SLOW_BLOCK = MAX_LENGTH - OVERHEAD - 7
READ_EVERY = 32
# Real devices that may be updated, and those an update was tried on.
REAL_PRODUCTS = ("zv300", "zv902", "za530", "za5305")
TRIED_PRODUCTS = ("zv300",)
SEND_TRIES = 3
STOP_REPORTS = 4
UPGRADING, FINISHED, REBOOTING = 3, 4, 6
SUCCESS = (1, 25)
BATTERY_LOW = 0xCC
# The goggles started and report on their own from here.
STARTED = 6
# Go on after a number of seconds, or ask again a second later.
WAIT, AGAIN = 0xC7, 0xC8
MAX_WAIT = 120.0
# Module states Assistant treats as errors: 3, and everything from 0x33.
MODULE_FAILED = 3
MODULE_ERRORS = 0x33
# From the table in Assistant that starts at 2.
REASONS = {
    2: "a module could not be updated",
    3: "the firmware is damaged or has the wrong signature",
    4: "this version is already installed",
    5: "it was cancelled",
    6: "it took too long",
    8: "the firmware is for another device",
    9: "going back to this version is not allowed",
    21: "the package could not be unpacked",
}


class UpdateError(Exception):
    """started is True once the goggles may have begun to write firmware."""

    def __init__(self, text, started=False):
        super().__init__(text)
        self.started = started


class NotOfferedError(UpdateError):
    """The device entered update mode in no way this app can use."""


@dataclass(frozen=True)
class File:
    path: str
    name: str
    size: int
    md5: bytes


@dataclass(frozen=True)
class Package:
    files: tuple
    product: str
    version: str
    rollback: int | None = None
    # The version of each module by its number, such as 2805.
    modules: dict = field(default_factory=dict)

    @property
    def size(self):
        return sum(file.size for file in self.files)

    @property
    def can_be_simple(self):
        return self.product in SIMPLE_PRODUCTS and len(self.files) == 2


@dataclass(frozen=True)
class Transfer:
    """How far a file got. gaps lists the missing blocks before the newest one as (first, count)."""

    newest: int
    gaps: tuple


@dataclass(frozen=True)
class ModuleState:
    module: str
    state: int
    progress: int

    @property
    def failed(self):
        return self.state == MODULE_FAILED or self.state >= MODULE_ERRORS


@dataclass(frozen=True)
class Report:
    stage: int
    # Percent while updating, the reason once it is finished.
    value: int
    modules: tuple


def load_package(folder):
    """List the files of a downloaded version in the order they are sent, after checking each one again."""
    configs = [name for name in os.listdir(folder) if name.endswith(".cfg.sig")]
    if len(configs) != 1:
        raise UpdateError("the folder has no signed config, or more than one")
    path = os.path.join(folder, configs[0])
    with open(path, "rb") as f:
        config = firmware.parse_config(f.read())
    if configs[0] != f"{config.product}.cfg.sig" or not config.modules:
        raise UpdateError("the signed config is not complete")
    files = [File(path, configs[0], os.path.getsize(path), bytes.fromhex(firmware.file_md5(path)))]
    for module in config.modules.values():
        path = os.path.join(folder, module.file)
        if not os.path.isfile(path):
            raise UpdateError(f"{module.file} is missing, download this version again")
        if os.path.getsize(path) != module.size or firmware.file_md5(path) != module.md5:
            raise UpdateError(f"{module.file} does not match the signed config, download this version again")
        files.append(File(path, module.file, module.size, bytes.fromhex(module.md5)))
    if any(not 0 < file.size <= 0xFFFFFFFF for file in files):
        raise UpdateError("a file is empty or too large")
    versions = {name: module.version for name, module in config.modules.items()}
    return Package(tuple(files), config.product, config.version, config.rollback, versions)


def build_enter():
    return bytes([MODE])


def build_prepare(size, package_type, way=USE_PACKETS):
    return struct.pack("<BQHB", 0, size, way, package_type)


def build_start(size, name):
    """The option at the end turns on the reports about arriving blocks. Without it, the goggles send none."""
    name = name.encode("ascii")
    return struct.pack("<BIB", START_FILE, size, len(name) + 1) + name + b"\0" + bytes([0, 1, 1])


def build_block(number, data):
    return struct.pack("<BI", BLOCK, number) + data


def build_end(md5):
    return bytes([END_FILE]) + md5


def build_begin():
    # Assistant always leaves the MD5 empty.
    return bytes(16)


def build_simple_enter():
    return bytes(2)


def build_simple_prepare(size):
    return struct.pack("<BQHB", 1, size, USE_SLOW, 0)


def build_slow_block(number, data):
    return struct.pack("<BIH", 0, number, len(data)) + data


def build_simple_start(md5):
    return b"\0" + md5


def write_tar(package, target):
    """Pack the signed config and all modules like Assistant does and return the size."""
    def set_owner(entry):
        entry.uid = entry.gid = 0
        entry.uname = entry.gname = "users"
        entry.mode = 0o777
        return entry

    with tarfile.open(fileobj=target, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for file in package.files:
            tar.add(file.path, file.name, recursive=False, filter=set_owner)
        size = tar.offset + 2 * tarfile.BLOCKSIZE
    # Python pads the end further than Assistant, which stops after two empty blocks.
    target.truncate(size)
    return size


def is_slow_reply(packet):
    return (packet.command_set, packet.command) == (0, SLOW_BLOCK) and packet.is_reply


def parse_slow_size(payload):
    """Return the block size from the reply to a prepared slow transfer."""
    size = struct.unpack_from("<H", payload, 1)[0] if len(payload) >= 3 else 0
    if not 0 < size <= MAX_SLOW_BLOCK:
        raise UpdateError(f"the device wants blocks of {size} bytes, which cannot work")
    return size


def parse_slow_reply(payload):
    """Return the number of the newest block that arrived, -1 before the first."""
    if len(payload) < 5 or payload[0] not in (0, OUT_OF_ORDER):
        raise UpdateError(f"the device could not store a block, code {payload[0] if payload else 0:#04x}")
    return struct.unpack_from("<i", payload, 1)[0]


def parse_enter(payload):
    """Return the way to send and the package type. Assistant prefers FTP, then packets, then slow packets."""
    ways = payload[1] if len(payload) > 1 else 0
    package_type = payload[3] if len(payload) > 3 else 1
    if ways & USE_PACKETS and package_type != ONE_TAR:
        return USE_PACKETS, package_type
    if ways & USE_SLOW:
        return USE_SLOW, package_type
    if ways & USE_PACKETS:
        raise NotOfferedError("the device wants the update as one file, which is not supported yet")
    raise NotOfferedError("the device does not take updates as packets")


def parse_wait(payload, at):
    """Return how many seconds to wait. Assistant waits at least two."""
    if len(payload) < at + 4:
        raise UpdateError("the device did not say how long to wait")
    return min(max(2, struct.unpack_from("<I", payload, at)[0]), MAX_WAIT)


def parse_start(payload):
    """Return the block size, how many blocks may be on their way at once and if the goggles report about them."""
    if len(payload) < 5:
        raise UpdateError("the device gave no block size")
    block, window = struct.unpack_from("<HH", payload, 1)
    if not 0 < block <= MAX_BLOCK or not window:
        raise UpdateError(f"the device wants blocks of {block} bytes and {window} at once, which cannot work")
    return block, window, len(payload) > 6 and payload[6] == 1


def is_transfer(packet):
    """Tell reports about a file from the replies to its start and end, which have other lengths."""
    return (packet.command_set, packet.command) == (0, TRANSFER) and packet.is_reply \
        and len(packet.payload) >= 5 and (len(packet.payload) - 5) % 8 == 0


def parse_transfer(payload):
    if payload[0]:
        raise UpdateError(f"the device could not store a block, code {payload[0]:#04x}")
    # It is -1 before the first block.
    newest = struct.unpack_from("<i", payload, 1)[0]
    return Transfer(newest, tuple(struct.iter_unpack("<II", payload[5:])))


def parse_report(payload):
    if len(payload) < 3 or len(payload) < 3 + 8 * (payload[2] & 0x1F):
        raise ValueError("the progress report is too short")
    modules = []
    for at in range(3, 3 + 8 * (payload[2] & 0x1F), 8):
        kind = payload[at]
        modules.append(ModuleState(f"{kind & 0x1F:02d}{kind >> 5:02d}", payload[at + 6], payload[at + 7]))
    return Report(payload[0], payload[1], tuple(modules))


def explain(report):
    text = REASONS.get(report.value, f"reason {report.value}")
    failed = [f"{module.module} with code {module.state}" for module in report.modules if module.failed]
    return f"{text}, module {', '.join(failed)}" if failed else text


def check_rollback(installed, package):
    """Refuse a version the device would refuse too. Return a warning if older ones will not work after it."""
    if installed is None or installed.rollback is None or package.rollback is None:
        # The device checks it again on its own.
        return None
    if package.rollback < installed.rollback:
        levels = f"it has anti-rollback level {package.rollback} and the installed one has {installed.rollback}"
        raise UpdateError(f"going back to {package.version} is not possible, {levels}")
    if package.rollback > installed.rollback:
        level = f"This version raises the anti-rollback level from {installed.rollback} to {package.rollback}."
        return f"{level} After that, going back to the installed version or others with a lower level is not possible."
    return None


class Installer(Device):
    """Runs one update.

    silence is how long the goggles may install without a report, 20 minutes like in Assistant. stall is how long a file
    may make no progress. reconnect opens every connected device again, since they restart during an update. settle is
    how long a restarted device may send no reports before its version shows whether the update is done.
    """

    def __init__(self, transport, silence=1200.0, stall=15.0, reconnect=None, settle=30.0):
        super().__init__(transport)
        self._silence = silence
        self._stall = stall
        self._reconnect = reconnect
        self._settle = settle
        self._expected = None
        self._serial = None
        self._module = None
        self._reports = []

    def _pushed(self, packet):
        if (packet.command_set, packet.command) == (0, STATUS) and packet.sender == self._module:
            # An unknown layout is left out, the silence limit still applies then.
            with contextlib.suppress(ValueError):
                self._reports.append(parse_report(packet.payload))

    def _is_routine(self, packet):
        return is_transfer(packet) or is_slow_reply(packet)

    def _ask(self, command, payload, timeout, what, started=False, tries=1, accepted=(0,)):
        # Mostly once, since a lost reply does not say whether the goggles went on.
        try:
            return self._exchange(0, command, NEEDS_REPLY, payload, self._module, timeout, tries, accepted=accepted)[1]
        except (DeviceError, TransportError) as e:
            raise UpdateError(f"{what}: {e}", started)

    def install(self, package, serial=None, progress=lambda text, percent: None, confirm=None):
        """Install a package on the goggles with this serial number. They restart on their own.

        confirm is asked once everything has arrived and gets a warning or None. Only True installs the package.
        """
        real = type(self._transport) is not SimulatedGoggles
        if real and (not serial or confirm is None):
            raise TypeError("a real device needs a serial number and a confirmation")
        progress("Checking the device", None)
        info = self.info()
        if info.product not in MODULES or info.firmware is None:
            raise UpdateError(f"updates are not known for {info.product}")
        if real and info.product not in REAL_PRODUCTS:
            raise UpdateError(f"updates are not supported on {info.product} yet")
        if info.product != package.product:
            raise UpdateError(f"this firmware is for {package.product}, not {info.product}")
        if serial is not None and info.serial != serial:
            raise UpdateError("this is not the device that was confirmed")
        self._module = MODULES[info.product].firmware
        self._serial = info.serial
        installed = self.installed(info.product)
        if installed and installed.product != info.product:
            raise UpdateError(f"the installed config is for {installed.product}, not {info.product}")
        warning = check_rollback(installed, package)

        self._expected = package.modules.get(f"{self._module.kind:02d}{self._module.index:02d}")

        progress("Entering update mode", None)
        simple = False
        try:
            way, package_type = self._enter()
        except NotOfferedError as e:
            if not package.can_be_simple:
                raise UpdateError(f"{e}, restart it")
            log.add("usb", f"{e}, trying the simple way")
            self._enter_simple()
            simple = True
        if simple:
            self._send_simple(package.files[1], progress)
        elif way == USE_SLOW:
            self._send_tar(package, package_type, progress)
        else:
            self._send_files(package, package_type, progress)
        if confirm is not None and confirm(warning) is not True:
            raise UpdateError("stopped, nothing was installed, restart the device")
        progress("The device checks the package", None)
        self._reports.clear()
        # From here a lost reply can mean that the goggles are already writing.
        what = "the device did not accept the package"
        command, begin = START, build_begin()
        if simple:
            command, begin = SIMPLE_START, build_simple_start(package.files[1].md5)
        accepted = (0, STARTED, SIMPLE_STARTED, BATTERY_LOW)
        reply = self._ask(command, begin, 120.0, what, True, accepted=accepted)
        if reply[0] == BATTERY_LOW:
            raise UpdateError("the battery is too low for an update, nothing was installed, restart the device")
        self._follow(progress)

    def _ask_patiently(self, command, payload, what, wait_at, accepted=(0,)):
        """Ask until the goggles are ready. wait_at is where the reply holds the seconds to wait."""
        end = time.monotonic() + MAX_WAIT
        while True:
            reply = self._ask(command, payload, 10.0, what, accepted=(*accepted, WAIT, AGAIN))
            if reply[0] == WAIT:
                self._pause(parse_wait(reply, wait_at))
            if reply[0] != AGAIN:
                return reply
            if time.monotonic() > end:
                raise UpdateError(f"{what}: the device stays busy")
            self._pause(1.0)

    def _pause(self, seconds):
        """Wait, but keep reading what the goggles send."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            try:
                packets = self._receive(left)
            except TransportError as e:
                raise UpdateError(f"lost the device: {e}")
            for packet in packets:
                if not packet.is_reply:
                    self._pushed(packet)

    def _enter(self):
        # Any code is accepted here, a refusal means that Assistant's way does not work.
        reply = self._ask_to_enter(build_enter(), range(256))
        if reply[0] not in (0, WAIT):
            raise NotOfferedError(f"the device refused to enter update mode, code {reply[0]:#04x}")
        return parse_enter(reply)

    def _enter_simple(self):
        reply = self._ask_to_enter(build_simple_enter())
        if len(reply) < 3 or not reply[1] & USE_SLOW:
            raise UpdateError("the device does not take updates this way, restart it")

    def _ask_to_enter(self, payload, accepted=(0, BATTERY_LOW)):
        reply = self._ask_patiently(ENTER, payload, "cannot enter update mode", 3, accepted)
        if reply[0] == BATTERY_LOW:
            raise UpdateError("the battery is too low for an update")
        if reply[0] == WAIT:
            # The seconds are in between here.
            reply = reply[:3] + reply[11:]
        return reply

    def _send_tar(self, package, package_type, progress):
        """Send everything as one tar in slow packets."""
        try:
            with tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, "update.tar")
                with open(path, "wb") as target:
                    size = write_tar(package, target)
                file = File(path, f"{package.product}.tar", size, b"")
                # Like Assistant, name the size of the files, and that of the tar only for this package type.
                announced = size if package_type == ONE_TAR else package.size
                self._send_slowly(file, build_prepare(announced, package_type, USE_SLOW), None, SLOW_WINDOW, progress)
        except OSError as e:
            raise UpdateError(f"cannot pack the files: {e}, nothing was installed, restart the device")

    def _send_simple(self, file, progress):
        self._send_slowly(file, build_simple_prepare(file.size), SIMPLE_SIZE, SIMPLE_WINDOW, progress)

    def _send_slowly(self, file, prepare, block, window, progress):
        """Send one file in short bursts. The device answers the last block of each with the newest one it has.

        Without a block size, the device names it.
        """
        def send(number, wanted):
            f.seek(number * block)
            data = f.read(block)
            if len(data) != min(block, file.size - number * block):
                raise UpdateError(f"{file.name} changed while it was sent")
            self._send_quietly(SLOW_BLOCK, build_slow_block(number, data), NEEDS_REPLY if wanted else 0)

        arrived = sent = 0
        limit = window
        try:
            reply = self._ask_patiently(PREPARE, prepare, "cannot prepare the transfer", 1)
            if reply[0] == WAIT and not block:
                # Where the block size is then is not known.
                raise UpdateError("the device asked to wait and gave no block size")
            block = block or parse_slow_size(reply)
            total = -(-file.size // block)
            log.add("usb", f"sending {file.name}, {file.size} bytes in blocks of {block}")
            changed = time.monotonic()
            with open(file.path, "rb") as f:
                while arrived < total:
                    end = min(arrived + limit, total)
                    for number in range(arrived, end):
                        send(number, number == end - 1)
                    sent = max(sent, end)
                    newest = self._wait_for_slow(self._sequence, self._stall / 5)
                    if newest >= sent:
                        raise UpdateError("the device reports a block that was not sent")
                    limit = min(window, limit * 2) if newest + 1 >= end else max(1, limit // 2)
                    if newest + 1 > arrived:
                        arrived, changed = newest + 1, time.monotonic()
                        progress("Sending", arrived * 100 // total)
                    elif time.monotonic() - changed > self._stall:
                        log.add("usb", f"stalled after block {arrived} of {total}")
                        raise UpdateError(f"the device stopped taking {file.name}")
        except (UpdateError, TransportError, OSError) as e:
            raise UpdateError(f"{e}, nothing was installed, restart the device")
        log.add("usb", f"sent {file.name}")

    def _wait_for_slow(self, sequence, timeout):
        """Return the newest block the device names until it answers this packet, -1 without an answer."""
        newest = -1
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            for packet in self._receive(left):
                if not packet.is_reply:
                    self._pushed(packet)
                elif is_slow_reply(packet) and packet.sender == self._module:
                    newest = max(newest, parse_slow_reply(packet.payload))
                    if packet.sequence == sequence:
                        return newest
        return newest

    def _send_files(self, package, package_type, progress):
        done = 0
        try:
            self._ask_patiently(PREPARE, build_prepare(package.size, package_type), "cannot prepare the transfer", 1)
            for file in package.files:
                self._send_file(file, lambda sent: progress("Sending", (done + sent) * 100 // package.size))
                done += file.size
        except (UpdateError, TransportError, OSError) as e:
            raise UpdateError(f"{e}, nothing was installed, restart the device")

    def _send_file(self, file, progress):
        what = f"the device did not take {file.name}"
        for attempt in range(1, SEND_TRIES + 1):
            reply = self._ask(TRANSFER, build_start(file.size, file.name), 5.0, what, tries=3)
            block, window, reports = parse_start(reply)
            text = f"sending {file.name}, {file.size} bytes in blocks of {block}, {window} at once"
            log.add("usb", f"{text}, {'with' if reports else 'without'} reports")
            if not reports and file.size > block * window:
                raise UpdateError(f"the device does not report about {file.name}, which is too large without that")
            with open(file.path, "rb") as f:
                reported = self._send_blocks(f, file, block, window, reports, progress)
            try:
                self._ask(TRANSFER, build_end(file.md5), 30.0, f"{file.name} did not arrive whole", tries=3)
                break
            except UpdateError:
                # Without reports, this is the first sign of a lost block.
                if reported or attempt == SEND_TRIES:
                    raise
        progress(file.size)
        log.add("usb", f"sent {file.name}")

    def _send_blocks(self, f, file, block, window, reports, progress):
        """Send all blocks. Return if the goggles reported that they arrived."""
        # Assistant also starts with a quarter of the window, then goes faster or slower depending on lost blocks.
        limit = max(1, window // 4) if reports else window
        total = -(-file.size // block)

        def send(number):
            f.seek(number * block)
            data = f.read(block)
            if len(data) != min(block, file.size - number * block):
                raise UpdateError(f"{file.name} changed while it was sent")
            self._send_block(number, data)

        # Blocks before arrived are stored, except for the gaps. following is the next one to send.
        arrived = following = sent = 0
        gaps = ()
        reported = False
        changed = tried = time.monotonic()
        while arrived < total or gaps:
            # The goggles only have room for one window after the first missing block.
            end = min(total, (gaps[0][0] if gaps else arrived) + window, arrived + limit)
            burst = min(end, following + READ_EVERY)
            for number in range(following, burst):
                send(number)
            following = max(following, burst)
            sent = max(sent, following)
            report = self._read_transfer(0.001 if following < end else 0.05, sent)
            now = time.monotonic()
            if report:
                if not reported:
                    log.add("usb", f"first report about {file.name}, newest block {report.newest}")
                reported = True
                limit = max(min(512, window), limit // 2) if report.gaps else min(window, limit + 256)
                if (report.newest + 1, report.gaps) != (arrived, gaps):
                    changed = tried = now
                    arrived, gaps = report.newest + 1, report.gaps
                    progress(min(arrived * block, file.size))
                for first, count in gaps:
                    for number in range(first, first + count):
                        send(number)
            if now - changed > self._stall:
                missing = sum(count for _, count in gaps)
                state = f"{arrived} of {total} arrived, {missing} missing before that" if reported else "no reports"
                log.add("usb", f"stalled after sending {sent} blocks, {state}")
                raise UpdateError(f"the device stopped taking {file.name}")
            if now - tried > self._stall / 10 and not gaps:
                if not reported and following == total <= window:
                    return False
                # Nothing after the newest block is reported as missing, so those are sent again.
                tried, following = now, arrived
        return True

    def _send_block(self, number, data):
        # Assistant sets the same flag, but blocks that arrive get no reply.
        self._send_quietly(TRANSFER, build_block(number, data), NEEDS_REPLY)

    def _send_quietly(self, command, payload, flags):
        """Send a block. It is not logged, since a version has hundreds of thousands of them."""
        self._sequence = self._sequence % 0xFFFF + 1
        self._transport.write(Packet(PC, self._module, self._sequence, flags, 0, command, payload).pack())

    def _read_transfer(self, timeout, sent):
        """Return the newest believable report, None without one."""
        latest = None
        for packet in self._receive(timeout):
            if not packet.is_reply:
                self._pushed(packet)
            elif is_transfer(packet) and packet.sender == self._module:
                report = parse_transfer(packet.payload)
                # One about the file before can still arrive, and it can't name blocks that were not sent.
                known = report.newest < sent
                if known and all(count and first + count <= report.newest for first, count in report.gaps):
                    latest = report
        return latest

    def _follow(self, progress):
        """Show the reports until the goggles say the update has ended."""
        waiting = "keep it on and connected, and do not start again until it responds"
        last = time.monotonic()
        # When the device came back from a restart, as long as it sent no report since then.
        returned = None
        while True:
            while self._reports:
                last, returned = time.monotonic(), None
                report = self._reports.pop(0)
                if report.stage == FINISHED:
                    self._stop_reports()
                    if report.value not in SUCCESS:
                        raise UpdateError(f"the update failed: {explain(report)}", True)
                    return
                if report.stage in (UPGRADING, REBOOTING):
                    progress("Installing, do not unplug the device", min(report.value, 100))
            if returned and time.monotonic() - returned > self._settle:
                returned = None
                if self._runs_new_version():
                    return
            if time.monotonic() - last > self._silence:
                raise UpdateError(f"the device stopped reporting, {waiting}", True)
            try:
                packets = self._receive(min(0.5, self._silence))
            except TransportError as e:
                progress("Waiting for the device to restart, keep it on and connected", None)
                if not self._come_back(last + self._silence):
                    raise UpdateError(f"lost the device: {e}, {waiting}", True)
                returned = time.monotonic()
                continue
            for packet in packets:
                if not packet.is_reply:
                    self._pushed(packet)

    def _runs_new_version(self):
        """A device may finish while it restarts, then only its version tells."""
        with contextlib.suppress(DeviceError, TransportError):
            version = self.info().firmware
            log.add("usb", f"no reports since the restart, installed is {version}, expected {self._expected}")
            return version is not None and version == self._expected
        return False

    def _come_back(self, deadline):
        """Connect to the same goggles again. They go on with the update and its reports after a restart."""
        super().close()
        while self._reconnect and time.monotonic() < deadline:
            time.sleep(min(1.0, self._silence / 10))
            with contextlib.suppress(TransportError):
                for transport in self._reconnect():
                    self._transport, self._decoder = transport, Decoder()
                    with contextlib.suppress(DeviceError, TransportError):
                        if self._serial and self.info().serial == self._serial:
                            log.add("usb", "the device is back")
                            return True
                    transport.close()
        return False

    def _stop_reports(self):
        # The result is known already, so a missing reply does not matter.
        with contextlib.suppress(DeviceError, TransportError):
            self._exchange(0, CONTROL, NEEDS_REPLY, bytes([STOP_REPORTS]), self._module, 1.0, tries=2)
