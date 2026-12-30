"""Installs firmware on pretend goggles. It refuses real ones until this was tried further."""

import contextlib
import hashlib
import os
import socket
import struct
import tarfile
import time
from dataclasses import dataclass

from . import firmware
from .device import MODULES, Device, DeviceError
from .duml import NEEDS_REPLY
from .ftp import Ftp, FtpError
from .simulator import SimulatedGoggles, SimulatedNetwork
from .tcp import GOGGLES_IP
from .transport import TransportError

ENTER, PREPARE, VERIFY, REBOOT, CONTROL, STATUS = 0x07, 0x08, 0x0A, 0x0B, 0x41, 0x42
# What Assistant sends for a normal update. It uses 5 to force one.
MODE = 4
FTP_WORKS = 0x02
USE_FTP_AND_TAR = 0x0002 | 0x0400
STOP_REPORTS = 4
UPGRADING, FINISHED, REBOOTING = 3, 4, 6
SUCCESS = (1, 25)
BATTERY_LOW = 0xCC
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


@dataclass(frozen=True)
class Package:
    path: str
    size: int
    md5: bytes
    product: str
    version: str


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


def build_package(folder, path):
    """Pack a downloaded version into one tar after checking every module again."""
    configs = [name for name in os.listdir(folder) if name.endswith(".cfg.sig")]
    if len(configs) != 1:
        raise UpdateError("the folder has no signed config, or more than one")
    with open(os.path.join(folder, configs[0]), "rb") as f:
        config = firmware.parse_config(f.read())
    if configs[0] != f"{config.product}.cfg.sig" or not config.modules:
        raise UpdateError("the signed config is not complete")
    names = [configs[0]]
    for module in sorted(config.modules.values(), key=lambda m: m.id):
        file = os.path.join(folder, module.file)
        if not os.path.isfile(file):
            raise UpdateError(f"{module.file} is missing, download this version again")
        if os.path.getsize(file) != module.size or firmware.file_md5(file) != module.md5:
            raise UpdateError(f"{module.file} does not match the signed config, download this version again")
        names.append(module.file)

    def plain(info):
        info.uid = info.gid = info.mtime = 0
        info.uname = info.gname = ""
        info.mode = 0o644
        return info

    with tarfile.open(path, "w", format=tarfile.USTAR_FORMAT) as tar:
        for name in names:
            tar.add(os.path.join(folder, name), name, recursive=False, filter=plain)
    size = os.path.getsize(path)
    if size > 0xFFFFFFFF:
        raise UpdateError("the package is too large")
    return Package(path, size, bytes.fromhex(firmware.file_md5(path)), config.product, config.version)


def build_enter():
    return bytes([0, MODE]) + b"\0" * 7


def build_prepare(size):
    return struct.pack("<BI6xH", 0, size, USE_FTP_AND_TAR)


def build_verify(md5):
    return b"\0" + md5


def build_reboot():
    return struct.pack("<BBI8x", 1, 1, 1000)


def parse_prepare(payload):
    """Return the IP address, port and file name to upload to."""
    if len(payload) < 8:
        raise UpdateError("the goggles gave no place for the upload")
    name = payload[7:].split(b"\0")[0].decode("ascii", "replace")
    port = struct.unpack_from("<H", payload, 5)[0]
    return socket.inet_ntoa(payload[1:5]), port, name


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


class Installer(Device):
    """Runs one update. network opens connections to the goggles, login is a user and a password."""

    def __init__(self, transport, network, login, silence=120.0):
        if type(transport) is not SimulatedGoggles or type(network) is not SimulatedNetwork:
            raise TypeError("updates only run on simulated goggles for now")
        super().__init__(transport)
        self._network = network
        self._login = login
        self._silence = silence
        self._module = None
        self._reports = []

    def _pushed(self, packet):
        if (packet.command_set, packet.command) == (0, STATUS) and packet.sender == self._module:
            # An unknown layout is left out, the silence limit still applies then.
            with contextlib.suppress(ValueError):
                self._reports.append(parse_report(packet.payload))

    def _ask(self, command, payload, timeout, what, started=False):
        # Only once, since a lost reply does not say whether the goggles went on.
        try:
            return self._exchange(0, command, NEEDS_REPLY, payload, self._module, timeout, tries=1)[1]
        except (DeviceError, TransportError) as e:
            raise UpdateError(f"{what}: {e}", started)

    def _connect(self):
        ftp = Ftp(self._network)
        try:
            ftp.login(*self._login)
        except (FtpError, TransportError):
            ftp.close()
            raise
        return ftp

    def install(self, package, serial=None, progress=lambda text, percent: None):
        """Install a package on the goggles with this serial number, then restart them."""
        progress("Checking the goggles", None)
        info = self.info()
        if info.product not in MODULES or info.firmware is None:
            raise UpdateError(f"updates are not known for {info.product}")
        if info.product != package.product:
            raise UpdateError(f"this firmware is for {package.product}, not {info.product}")
        if serial is not None and info.serial != serial:
            raise UpdateError("these are not the goggles that were confirmed")
        if os.path.getsize(package.path) != package.size:
            raise UpdateError("the package changed, build it again")
        self._module = MODULES[info.product].firmware

        # Tried first, because nothing on the goggles has changed yet if it fails.
        progress("Checking the connection for the upload", None)
        try:
            self._connect().close()
        except (FtpError, TransportError) as e:
            raise UpdateError(f"cannot upload to the goggles: {e}")

        progress("Entering update mode", None)
        self._enter()
        self._upload(package, progress)
        progress("The goggles check the package", None)
        self._reports.clear()
        # From here a lost reply can mean that the goggles are already writing.
        self._ask(VERIFY, build_verify(package.md5), 120.0, "the goggles did not accept the package", True)
        self._follow(progress)
        progress("Restarting the goggles", None)
        self._ask(REBOOT, build_reboot(), 5.0, "the update is done, but restart the goggles yourself", True)

    def _enter(self):
        try:
            reply = self._exchange(0, ENTER, NEEDS_REPLY, build_enter(), self._module, 10.0, tries=1)[1]
        except DeviceError as e:
            if f"code {BATTERY_LOW:#04x}" in str(e):
                raise UpdateError("the battery is too low for an update")
            raise UpdateError(f"cannot enter update mode: {e}")
        except TransportError as e:
            raise UpdateError(f"cannot enter update mode: {e}")
        if len(reply) < 2 or not reply[1] & FTP_WORKS:
            raise UpdateError("the goggles do not take updates over FTP, restart them")

    def _upload(self, package, progress):
        restart = "nothing was installed, restart the goggles"
        try:
            reply = self._ask(PREPARE, build_prepare(package.size), 10.0, "cannot prepare the upload")
            address, port, name = parse_prepare(reply)
            if address != GOGGLES_IP or port not in (0, 21):
                raise UpdateError(f"the goggles named an unexpected place for the upload, {address}:{port}")
            ftp = self._connect()
            digest = hashlib.md5()
            try:
                with open(package.path, "rb") as f:
                    ftp.upload(name, _Hashed(f, digest), package.size, lambda done, total: progress(
                        "Uploading", done * 100 // total,
                    ))
            finally:
                ftp.close()
            if digest.digest() != package.md5:
                raise UpdateError("the package changed during the upload")
        except (UpdateError, FtpError, TransportError, OSError) as e:
            raise UpdateError(f"{e}, {restart}")

    def _follow(self, progress):
        """Show the reports until the goggles say the update has ended."""
        waiting = "keep them on and connected, and do not start again until they respond"
        last = time.monotonic()
        while True:
            while self._reports:
                last = time.monotonic()
                report = self._reports.pop(0)
                if report.stage == FINISHED:
                    self._stop_reports()
                    if report.value not in SUCCESS:
                        raise UpdateError(f"the update failed: {explain(report)}", True)
                    return
                if report.stage in (UPGRADING, REBOOTING):
                    progress("Installing, do not unplug the goggles", min(report.value, 100))
            if time.monotonic() - last > self._silence:
                raise UpdateError(f"the goggles stopped reporting, {waiting}", True)
            try:
                packets = self._receive(min(0.5, self._silence))
            except TransportError as e:
                raise UpdateError(f"lost the goggles: {e}, {waiting}", True)
            for packet in packets:
                if not packet.is_reply:
                    self._pushed(packet)

    def _stop_reports(self):
        # The result is known already, so a missing reply does not matter.
        with contextlib.suppress(DeviceError, TransportError):
            self._exchange(0, CONTROL, NEEDS_REPLY, bytes([STOP_REPORTS]), self._module, 1.0, tries=2)


class _Hashed:
    """Hashes a file while it is read, so what was sent is what gets confirmed."""

    def __init__(self, file, digest):
        self._file = file
        self._digest = digest

    def read(self, size):
        data = self._file.read(size)
        self._digest.update(data)
        return data
