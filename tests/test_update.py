import hashlib
import io
import os
import tarfile

import pytest

from openfpvassistant import ftp, simulator, update
from openfpvassistant.cli import main
from openfpvassistant.device import Device
from openfpvassistant.simulator import FTP_LOGIN, SimulatedGoggles, SimulatedNetwork
from openfpvassistant.update import Installer, UpdateError

NEW = "zv902_2805_v10.00.69.07_20261217.pro.fw.sig"
OTHER = "zv902_1403_v48.00.00.84_20260114.pro.fw.sig"


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "version").mkdir()
    simulator.write_version(tmp_path / "version")
    return tmp_path / "version"


@pytest.fixture
def package(folder, tmp_path):
    return update.build_package(folder, tmp_path / "package.tar")


@pytest.fixture
def goggles():
    return SimulatedGoggles()


def commands(goggles):
    return [packet.command for packet in goggles.received if packet.command not in (0x01, 0x32)]


def install(goggles, package, network=None, login=FTP_LOGIN, **options):
    steps = []
    network = network or SimulatedNetwork(goggles)
    installer = Installer(goggles, network, login, silence=0.05)
    installer.install(package, progress=lambda text, percent: steps.append((text, percent)), **options)
    return steps


def test_messages_have_the_traced_layout():
    assert update.build_enter() == bytes.fromhex("000400000000000000")
    assert update.build_prepare(0x01020304) == bytes.fromhex("00040302010000000000000204")
    assert update.build_verify(b"m" * 16) == b"\0" + b"m" * 16
    assert update.build_reboot() == bytes.fromhex("0101e8030000") + b"\0" * 8
    reply = b"\0" + bytes([192, 168, 60, 2]) + b"\0\0" + b"update.tar".ljust(64, b"\0")
    assert update.parse_prepare(reply) == ("192.168.60.2", 0, "update.tar")


def test_report_layout():
    report = update.parse_report(bytes.fromhex("032a02" "bc010000000001" "2a" "6e01000000003305"))
    assert (report.stage, report.value) == (3, 42)
    assert [(m.module, m.state, m.progress, m.failed) for m in report.modules] == [
        ("2805", 1, 42, False), ("1403", 0x33, 5, True),
    ]
    with pytest.raises(ValueError):
        update.parse_report(bytes.fromhex("032a02bc01"))


def test_package_holds_config_and_modules(package, folder):
    with tarfile.open(package.path) as tar:
        assert tar.getnames() == ["zv902.cfg.sig", OTHER, NEW]
        assert tar.extractfile(NEW).read() == (folder / NEW).read_bytes()
    assert package.md5 == hashlib.md5(open(package.path, "rb").read()).digest()
    assert (package.product, package.version) == ("zv902", "01.00.1700")


def test_damaged_or_missing_module_is_not_packed(folder, tmp_path):
    (folder / OTHER).write_bytes(b"dem0" * 100)
    with pytest.raises(UpdateError, match="does not match"):
        update.build_package(folder, tmp_path / "a.tar")
    os.remove(folder / OTHER)
    with pytest.raises(UpdateError, match="missing"):
        update.build_package(folder, tmp_path / "a.tar")
    assert not (tmp_path / "a.tar").exists()


def test_install(goggles, package):
    steps = install(goggles, package, serial="DEMO0000000000")
    assert commands(goggles) == [0x07, 0x08, 0x0A, 0x41, 0x0B]
    assert goggles.restarted
    assert Device(goggles).info().firmware == "10.00.69.07"
    assert [percent for text, percent in steps if text.startswith("Installing")] == [0, 40, 80]
    assert ("Uploading", 100) in steps


@pytest.mark.parametrize("login", [("demo", "wrong"), ("", "")])
def test_refused_login_changes_nothing(goggles, package, login):
    with pytest.raises(UpdateError, match="refused the login") as e:
        install(goggles, package, login=login)
    assert not e.value.started
    assert commands(goggles) == []


def test_wrong_goggles_are_refused(goggles, package):
    with pytest.raises(UpdateError, match="not the goggles that were confirmed"):
        install(goggles, package, serial="DEMO0000000001")
    other = SimulatedGoggles(board=b"zv300 gl Ver.A")
    with pytest.raises(UpdateError, match="is for zv902, not zv300"):
        install(other, package)
    assert commands(goggles) == commands(other) == []


def test_low_battery(goggles, package):
    goggles.battery_low = True
    with pytest.raises(UpdateError, match="battery") as e:
        install(goggles, package)
    assert not e.value.started and commands(goggles) == [0x07]


def test_cable_pulled_during_upload(goggles, package):
    network = SimulatedNetwork(goggles)
    network.break_after = 70_000
    with pytest.raises(UpdateError, match="nothing was installed") as e:
        install(goggles, package, network)
    assert not e.value.started
    assert commands(goggles) == [0x07, 0x08]
    # Trying again after that works.
    network.break_after = None
    install(goggles, package, network)
    assert goggles.restarted


def test_damaged_upload_is_not_installed(goggles, package, monkeypatch):
    def damage(self, data):
        self.received += data[:-1] + bytes([data[-1] ^ 1])

    monkeypatch.setattr(simulator._FtpData, "send", damage)
    with pytest.raises(UpdateError, match="did not accept the package"):
        install(goggles, package)
    assert goggles.update_state == "waiting" and not goggles.restarted


def test_package_changed_after_check(goggles, package):
    data = bytearray(open(package.path, "rb").read())
    data[-2000] ^= 1
    with open(package.path, "wb") as f:
        f.write(data)
    with pytest.raises(UpdateError, match="changed during the upload"):
        install(goggles, package)
    assert commands(goggles) == [0x07, 0x08]


@pytest.mark.parametrize("reason, text", [(3, "wrong signature"), (9, "not allowed"), (77, "reason 77")])
def test_failed_update_is_explained_and_not_restarted(goggles, package, reason, text):
    goggles.update_plan = [(3, 10), (4, reason)]
    with pytest.raises(UpdateError, match=f"{text}.*2805 with code 55") as e:
        install(goggles, package)
    assert e.value.started and not goggles.restarted
    assert Device(goggles).info().firmware == "10.00.67.17"


def test_goggles_that_go_silent(goggles, package, monkeypatch):
    monkeypatch.setattr(goggles, "_report", lambda: None)
    with pytest.raises(UpdateError, match="stopped reporting.*do not start again") as e:
        install(goggles, package)
    assert e.value.started and not goggles.restarted


def test_unexpected_upload_address(goggles, package, monkeypatch):
    monkeypatch.setattr(simulator, "GOGGLES_IP", "10.0.0.1")
    with pytest.raises(UpdateError, match="unexpected place"):
        install(goggles, package)


def test_real_goggles_are_refused(goggles, package):
    class Other(SimulatedGoggles):
        pass

    with pytest.raises(TypeError):
        Installer(Other(), SimulatedNetwork(goggles), FTP_LOGIN)
    with pytest.raises(TypeError):
        Installer(goggles, object(), FTP_LOGIN)


def test_upload_name_and_login_are_checked(goggles):
    connection = ftp.Ftp(SimulatedNetwork(goggles))
    with pytest.raises(ftp.FtpError):
        connection.login("demo\r\nSTOR x", "demo")
    connection.login(*FTP_LOGIN)
    for name in ("../x", "/x", "a\r\nDELE b", ""):
        with pytest.raises(ftp.FtpError):
            connection.upload(name, io.BytesIO(b""), 0)


def test_command_only_runs_on_pretend_goggles(capsys):
    assert main(["update", "--demo"]) == 0
    assert "pretend goggles are updated" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["update"])
