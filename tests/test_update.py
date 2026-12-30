import hashlib
import io
import os
import random
import struct

import pytest

from openfpvassistant import connected, device, log, simulator, update
from openfpvassistant.cli import main
from openfpvassistant.device import Device
from openfpvassistant.duml import IS_REPLY, NEEDS_REPLY, Packet
from openfpvassistant.simulator import SimulatedGoggles
from openfpvassistant.update import Installer, UpdateError

NEW = "zv902_2805_v10.00.69.07_20261217.pro.fw.sig"
OTHER = "zv902_1403_v48.00.00.84_20260114.pro.fw.sig"


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "version").mkdir()
    simulator.write_version(tmp_path / "version")
    return tmp_path / "version"


@pytest.fixture
def package(folder):
    return update.load_package(folder)


@pytest.fixture
def goggles():
    goggles = SimulatedGoggles()
    goggles.report_every = 0.002
    return goggles


def commands(goggles):
    """List the update commands without the blocks, the start and end of a file as 0x2A and their action."""
    packets = [packet for packet in goggles.received if packet.command not in (0x01, 0x32, 0x4F)]
    return [
        (packet.command, packet.payload[0]) if packet.command == 0x2A else packet.command
        for packet in packets if (packet.command, packet.payload[0]) != (0x2A, 4)
    ]


FILES = [(0x2A, 1), (0x2A, 3)] * 3


def install(goggles, package, stall=0.3, **options):
    steps = []
    installer = Installer(goggles, silence=0.05, stall=stall)
    installer.install(package, progress=lambda text, percent: steps.append((text, percent)), **options)
    return steps


def test_messages_have_the_traced_layout():
    assert update.build_enter() == b"\4"
    assert update.build_prepare(0x01020304, 1) == bytes.fromhex("00" "0403020100000000" "0200" "01")
    start = bytes.fromhex("01" "04030201" "06") + b"a.sig" + bytes.fromhex("00" "000101")
    assert update.build_start(0x01020304, "a.sig") == start
    assert update.build_block(5, b"data") == bytes.fromhex("0405000000") + b"data"
    assert update.build_end(b"m" * 16) == b"\3" + b"m" * 16
    assert update.build_begin() == b"\0" * 16


def test_replies_have_the_traced_layout():
    # The first is what a Goggles N3 answered.
    assert update.parse_enter(bytes.fromhex("000200")) == (update.USE_PACKETS, 1)
    assert update.parse_enter(bytes.fromhex("00030002")) == (update.USE_PACKETS, 2)
    for reply in ("000100", "00020003", "00"):
        with pytest.raises(UpdateError):
            update.parse_enter(bytes.fromhex(reply))
    assert update.parse_start(bytes.fromhex("00840340000101")) == (900, 64, True)
    # What an N3 answered when the reports were not asked for.
    assert update.parse_start(bytes.fromhex("00d40388130100")) == (980, 5000, False)
    for reply in ("00000040000100", "00840300000100", "00ff0f40000100", "0084"):
        with pytest.raises(UpdateError):
            update.parse_start(bytes.fromhex(reply))


def test_transfer_report_layout():
    assert update.parse_transfer(bytes.fromhex("00ffffffff")) == update.Transfer(-1, ())
    report = bytes.fromhex("00" "0a000000" "0200000003000000" "0800000001000000")
    assert update.parse_transfer(report) == update.Transfer(10, ((2, 3), (8, 1)))
    with pytest.raises(UpdateError, match="code 0x05"):
        update.parse_transfer(bytes.fromhex("05ffffffff"))

    def reply(size, flags=IS_REPLY):
        return Packet(simulator.SYSTEM, simulator.PC, 1, flags, 0, 0x2A, bytes(size))

    assert [size for size in range(32) if update.is_transfer(reply(size))] == [5, 13, 21, 29]
    assert not update.is_transfer(reply(5, NEEDS_REPLY))


def test_report_layout():
    report = update.parse_report(bytes.fromhex("032a02" "bc010000000001" "2a" "6e01000000003305"))
    assert (report.stage, report.value) == (3, 42)
    assert [(m.module, m.state, m.progress, m.failed) for m in report.modules] == [
        ("2805", 1, 42, False), ("1403", 0x33, 5, True),
    ]
    with pytest.raises(ValueError):
        update.parse_report(bytes.fromhex("032a02bc01"))


def test_package_lists_config_first(package, folder):
    assert [file.name for file in package.files] == ["zv902.cfg.sig", NEW, OTHER]
    for file in package.files:
        data = (folder / file.name).read_bytes()
        assert (file.size, file.md5) == (len(data), hashlib.md5(data).digest())
    assert (package.product, package.version) == ("zv902", "01.00.1700")


def test_damaged_or_missing_module_is_not_sent(folder):
    (folder / OTHER).write_bytes(b"dem0" * 100)
    with pytest.raises(UpdateError, match="does not match"):
        update.load_package(folder)
    os.remove(folder / OTHER)
    with pytest.raises(UpdateError, match="missing"):
        update.load_package(folder)


def test_install(goggles, package, folder):
    steps = install(goggles, package, serial="DEMO0000000000")
    assert commands(goggles) == [0x83, 0x84, *FILES, 0x85, 0x41]
    assert goggles.update_files == {file.name: (folder / file.name).read_bytes() for file in package.files}
    assert goggles.updated
    assert Device(goggles).info().firmware == "10.00.69.07"
    assert [percent for text, percent in steps if text.startswith("Installing")] == [0, 40, 80]
    sent = [percent for text, percent in steps if text == "Sending"]
    assert sent == sorted(sent) and sent[-1] == 100


@pytest.mark.parametrize("loss", [0.02, 0.3])
def test_lost_blocks_are_sent_again(goggles, package, folder, loss):
    chance = random.Random(4)
    goggles.lose = lambda number: chance.random() < loss
    install(goggles, package, stall=2.0)
    assert goggles.update_files[NEW] == (folder / NEW).read_bytes()
    assert goggles.updated


def test_lost_end_is_sent_again(goggles, package):
    lost = []

    def lose(number):
        # The goggles can't tell that the last blocks are missing, since nothing newer arrives.
        if number < 240 or number in lost:
            return False
        lost.append(number)
        return True

    goggles.lose = lose
    install(goggles, package)
    assert 244 in lost and goggles.updated


def test_blocks_that_never_arrive(goggles, package):
    goggles.lose = lambda number: number == 100
    with pytest.raises(UpdateError, match="stopped taking.*nothing was installed") as e:
        install(goggles, package)
    assert not e.value.started and 0x85 not in commands(goggles)
    # Only one window after the missing block may be sent.
    blocks = [p.payload for p in goggles.received if p.command == 0x2A and p.payload[0] == 4]
    numbers = [struct.unpack_from("<I", payload, 1)[0] for payload in blocks]
    assert max(numbers) == 100 + simulator.WINDOW - 1


@pytest.fixture
def small(folder):
    """A version whose files all fit into one window."""
    data = b"small" * 1000
    config = (folder / "zv902.cfg.sig").read_bytes()
    old = (folder / NEW).read_bytes()
    body = config[0xE0:].replace(hashlib.md5(old).hexdigest().encode(), hashlib.md5(data).hexdigest().encode())
    body = body.replace(f'size="{len(old)}"'.encode(), f'size="{len(data)}"'.encode())
    head = bytearray(config[:0xE0])
    struct.pack_into("<5I", head, 8, len(head) + len(body), 0, 0xE0, 0, len(body))
    (folder / "zv902.cfg.sig").write_bytes(bytes(head) + body)
    (folder / NEW).write_bytes(data)
    return update.load_package(folder)


def test_large_file_without_reports(goggles, package):
    goggles.can_report = False
    with pytest.raises(UpdateError, match="does not report about.*nothing was installed") as e:
        install(goggles, package)
    assert not e.value.started and 0x85 not in commands(goggles)


def test_stall_is_explained_in_the_log(goggles, package):
    goggles.lose = lambda number: number == 100
    with pytest.raises(UpdateError, match="stopped taking"):
        install(goggles, package)
    assert any("1 missing before that" in entry["text"] for entry in log.entries())


def test_small_files_without_reports(goggles, small, folder):
    package = small
    goggles.can_report = False
    install(goggles, package)
    assert commands(goggles) == [0x83, 0x84, *FILES, 0x85, 0x41]
    assert goggles.update_files == {file.name: (folder / file.name).read_bytes() for file in package.files}


def test_lost_block_without_reports(goggles, small):
    package = small
    goggles.can_report = False
    lost = []

    def lose(number):
        lost.append(number)
        return len(lost) == 1

    goggles.lose = lose
    install(goggles, package)
    assert commands(goggles)[2:6] == [(0x2A, 1), (0x2A, 3)] * 2
    assert goggles.updated


def test_file_that_never_arrives_without_reports(goggles, small):
    package = small
    goggles.can_report = False
    goggles.lose = lambda number: number == 0
    with pytest.raises(UpdateError, match="did not arrive whole.*nothing was installed") as e:
        install(goggles, package)
    assert not e.value.started
    assert commands(goggles) == [0x83, 0x84, *[(0x2A, 1), (0x2A, 3)] * update.SEND_TRIES]


def test_late_report_about_another_file(goggles, package, monkeypatch):
    start = goggles._start_file

    def late(payload):
        reply = start(payload)
        old = struct.pack("<Bi", 0, 10_000)
        goggles._replies.append(Packet(simulator.SYSTEM, simulator.PC, 9, IS_REPLY, 0, 0x2A, old).pack())
        return reply

    monkeypatch.setattr(goggles, "_start_file", late)
    install(goggles, package)
    assert goggles.updated


def test_blocks_are_not_logged(goggles, package):
    log.clear()
    install(goggles, package)
    lines = [entry["text"] for entry in log.entries()]
    assert f"sent {NEW}" in lines and len(lines) < 60


def test_wrong_goggles_are_refused(goggles, package):
    with pytest.raises(UpdateError, match="not the device that was confirmed"):
        install(goggles, package, serial="DEMO0000000001")
    other = SimulatedGoggles(board=b"zv300 gl Ver.A")
    with pytest.raises(UpdateError, match="is for zv902, not zv300"):
        install(other, package)
    assert commands(goggles) == commands(other) == []


def test_blocked_downgrade_is_refused_before_sending(goggles, package):
    goggles.config = simulator.make_config("zv902", "01.00.1800", rollback=1)
    with pytest.raises(UpdateError, match="going back to 01.00.1700 is not possible.*level 0.*has 1") as e:
        install(goggles, package)
    assert not e.value.started and commands(goggles) == []


@pytest.mark.parametrize("config, new, warned", [
    (simulator.make_config("zv902", "01.00.1600"), 1, True),
    (simulator.make_config("zv902", "01.00.1600", 1), 1, False),
    (None, 1, False), (b"damaged", 1, False),
])
def test_warning_about_a_higher_level(goggles, tmp_path, config, new, warned):
    simulator.write_version(tmp_path, rollback=new)
    goggles.config = config
    warnings = []
    install(goggles, update.load_package(tmp_path), confirm=lambda warning: warnings.append(warning) or True)
    assert [bool(warning) for warning in warnings] == [warned] and goggles.updated
    assert Device(goggles).installed("zv902").rollback == new


def test_config_of_another_product_is_refused(goggles, package):
    goggles.config = simulator.make_config("zv300", "01.00.0900")
    with pytest.raises(UpdateError, match="config is for zv300"):
        install(goggles, package)
    assert commands(goggles) == []


def test_low_battery(goggles, package):
    goggles.battery_low = True
    with pytest.raises(UpdateError, match="battery") as e:
        install(goggles, package)
    assert not e.value.started and commands(goggles) == [0x83]


def replace_replies(goggles, monkeypatch, **replies):
    """Give these replies first, then the normal ones."""
    answer = goggles._answer_update
    left = {int(name[1:], 16): list(values) for name, values in replies.items()}

    def replaced(command, payload):
        reply = answer(command, payload)
        return left[command].pop(0) if left.get(command) else reply

    monkeypatch.setattr(goggles, "_answer_update", replaced)


def test_old_commands_are_refused(goggles):
    # They start another kind of update on real goggles, which looks for a package that was never sent.
    for command, payload in ((0x07, b"\0\4" + bytes(7)), (0x08, bytes(13)), (0x0A, bytes(17))):
        assert goggles._answer_update(command, payload) == simulator.REFUSED


def test_low_battery_at_the_start(goggles, package, monkeypatch):
    replace_replies(goggles, monkeypatch, x85=[b"\xcc\x0a\x14"])
    with pytest.raises(UpdateError, match="battery is too low.*nothing was installed") as e:
        install(goggles, package)
    assert not e.value.started


def test_start_can_answer_with_success(goggles, package, monkeypatch):
    replace_replies(goggles, monkeypatch, x85=[b"\0"])
    install(goggles, package)
    assert goggles.updated


def test_refused_start_shows_the_code(goggles, package, monkeypatch):
    replace_replies(goggles, monkeypatch, x85=[b"\xf5"])
    with pytest.raises(UpdateError, match="did not accept the package.*0xf5") as e:
        install(goggles, package)
    assert e.value.started


def test_busy_goggles_are_asked_again(goggles, package, monkeypatch):
    pauses = []
    monkeypatch.setattr(Installer, "_pause", lambda self, seconds: pauses.append(seconds))
    wait = struct.pack("<BHQ", 0xC7, 2, 5)
    replace_replies(goggles, monkeypatch, x83=[b"\xc8", wait], x84=[struct.pack("<BQ", 0xC7, 7)])
    install(goggles, package)
    assert commands(goggles)[:4] == [0x83, 0x83, 0x84, FILES[0]]
    assert pauses == [1.0, 5, 7] and goggles.updated


def test_wait_must_be_complete():
    assert update.parse_wait(struct.pack("<BQ", 0xC7, 0), 1) == 2
    assert update.parse_wait(struct.pack("<BQ", 0xC7, 9999), 1) == update.MAX_WAIT
    with pytest.raises(UpdateError, match="how long"):
        update.parse_wait(b"\xc7\2\0", 3)


def test_cable_pulled_while_sending(goggles, package):
    goggles.blocks_left = 70
    with pytest.raises(UpdateError, match="no such device, nothing was installed") as e:
        install(goggles, package)
    assert not e.value.started and 0x85 not in commands(goggles)
    # Trying again after that works.
    goggles.blocks_left = None
    install(goggles, package)
    assert goggles.updated


def test_file_damaged_on_the_way(goggles, package, monkeypatch):
    store = simulator._IncomingFile.store
    monkeypatch.setattr(
        simulator._IncomingFile, "store",
        lambda self, number, data: store(self, number, data[:-1] + bytes([data[-1] ^ (number == 3)])),
    )
    with pytest.raises(UpdateError, match=f"{NEW} did not arrive whole.*nothing was installed") as e:
        install(goggles, package)
    assert not e.value.started and 0x85 not in commands(goggles)


def test_file_changed_after_check(goggles, package, folder):
    data = bytearray((folder / NEW).read_bytes())
    data[-2000] ^= 1
    (folder / NEW).write_bytes(data)
    with pytest.raises(UpdateError, match="did not arrive whole"):
        install(goggles, package)
    (folder / NEW).write_bytes(data[:-2000])
    with pytest.raises(UpdateError, match="changed while it was sent"):
        install(goggles, package)
    assert 0x85 not in commands(goggles)


def test_goggles_without_packets(goggles, package, monkeypatch):
    answer = goggles._answer_update
    monkeypatch.setattr(
        goggles, "_answer_update",
        lambda command, payload: b"\0\1\0" if command == 0x83 else answer(command, payload),
    )
    with pytest.raises(UpdateError, match="does not take updates as packets, restart it"):
        install(goggles, package)
    assert commands(goggles) == [0x83]


@pytest.mark.parametrize("reason, text", [(3, "wrong signature"), (9, "not allowed"), (77, "reason 77")])
def test_failed_update_is_explained(goggles, package, reason, text):
    goggles.update_plan = [(3, 10), (4, reason)]
    with pytest.raises(UpdateError, match=f"{text}.*2805 with code 55") as e:
        install(goggles, package)
    assert e.value.started and not goggles.updated
    assert Device(goggles).info().firmware == "10.00.67.17"


def test_goggles_that_go_silent(goggles, package, monkeypatch):
    monkeypatch.setattr(goggles, "_report", lambda: None)
    with pytest.raises(UpdateError, match="stopped reporting.*do not start again") as e:
        install(goggles, package)
    assert e.value.started and not goggles.updated


def reconnecting(goggles, *devices):
    return Installer(goggles, silence=0.3, stall=0.3, reconnect=lambda: iter(devices))


def test_goggles_restart_during_the_update(goggles, package):
    goggles.restart_after = 2
    reconnecting(goggles, SimulatedGoggles(serial=b"OTHER000000000"), goggles).install(package)
    assert goggles.restarts == 1 and goggles.updated
    assert Device(goggles).info().firmware == "10.00.69.07"


def test_goggles_that_do_not_come_back(goggles, package):
    goggles.restart_after = 1
    with pytest.raises(UpdateError, match="lost the device.*do not start again") as e:
        reconnecting(goggles, SimulatedGoggles(serial=b"OTHER000000000")).install(package)
    assert e.value.started and not goggles.updated


class RealGoggles(SimulatedGoggles):
    """Counts as real, since only SimulatedGoggles itself is pretend."""


@pytest.fixture
def n3(tmp_path):
    simulator.write_version(tmp_path, "zv300")
    goggles = RealGoggles(board=b"zv300 gl Ver.A")
    goggles.report_every = 0.002
    return goggles, update.load_package(tmp_path)


def test_real_goggles_are_only_updated_if_supported(package, monkeypatch):
    monkeypatch.setattr(update, "REAL_PRODUCTS", ("zv300",))
    goggles = RealGoggles()
    with pytest.raises(UpdateError, match="not supported on zv902"):
        install(goggles, package, serial="DEMO0000000000", confirm=lambda warning: True)
    assert commands(goggles) == []


def test_real_goggles_3_are_updated(package):
    goggles = RealGoggles()
    install(goggles, package, serial="DEMO0000000000", confirm=lambda warning: True)
    assert goggles.updated


@pytest.mark.parametrize("options", [{}, {"serial": "DEMO0000000000"}, {"confirm": lambda warning: True}])
def test_real_goggles_need_a_serial_number_and_confirmation(n3, options):
    goggles, package = n3
    with pytest.raises(TypeError):
        install(goggles, package, **options)
    assert goggles.received == []


@pytest.mark.parametrize("answer", [False, None, "install"])
def test_nothing_is_installed_without_confirmation(n3, answer):
    goggles, package = n3
    with pytest.raises(UpdateError, match="nothing was installed") as e:
        install(goggles, package, serial="DEMO0000000000", confirm=lambda warning: answer)
    assert not e.value.started and 0x85 not in commands(goggles)
    assert len(goggles.update_files) == len(package.files)


@pytest.fixture
def connected_n3(n3, monkeypatch):
    class Port:
        name, product = "pretend", 0x20

        def open(self):
            return n3[0]

    monkeypatch.setattr(device, "find_ports", lambda: [Port()])
    return n3


def run_with(monkeypatch, folder, *answers):
    answers = list(answers)
    monkeypatch.setattr("builtins.input", lambda text: answers.pop(0))
    return main(["update", str(folder)])


def test_command_updates_a_goggles_n3(connected_n3, tmp_path, monkeypatch, capsys):
    goggles, _ = connected_n3
    goggles.restart_after = 1
    assert run_with(monkeypatch, tmp_path, "send", "install") == 0
    assert goggles.updated and goggles.restarts == 1
    out = capsys.readouterr().out
    assert "update is done" in out and "DEMO0000000000" not in out


def test_command_stops_before_sending(connected_n3, tmp_path, monkeypatch):
    assert run_with(monkeypatch, tmp_path, "no") == 0
    assert commands(connected_n3[0]) == []


def test_command_stops_before_installing(connected_n3, tmp_path, monkeypatch, capsys):
    assert run_with(monkeypatch, tmp_path, "send", "") == 1
    assert "nothing was installed" in capsys.readouterr().err
    assert 0x85 not in commands(connected_n3[0])


def test_update_command_on_pretend_goggles(capsys):
    assert main(["update", "--demo"]) == 0
    out = capsys.readouterr().out
    assert "restart" in out and "pretend zv902 is updated" in out


@pytest.mark.parametrize("product", ["zv300", "za530", "za5305"])
def test_update_command_can_pretend_every_device(capsys, product):
    assert main(["update", "--demo", product]) == 0
    assert f"pretend {product} is updated" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["update"])


AIR_UNIT_FILE = "za530_0802_v10.00.18.08_20261216.ar1.pro.fw.sig"
DOWNGRADE = simulator.make_config("za530", "01.00.0500", rollback=1)


@pytest.fixture
def air_unit(tmp_path):
    simulator.write_version(tmp_path, "za530")
    return SimulatedGoggles(board=b"za530 Ver.A"), update.load_package(tmp_path)


@pytest.fixture
def simple_unit(air_unit):
    """An Air Unit that refuses Assistant's way."""
    unit, package = air_unit
    unit.ways, unit.simple_version = 0, 0x0A001208
    return unit, package


def update_commands(unit):
    return [(p.command, p.payload) for p in unit.received if p.command not in (0x01, 0x32, 0x4F, 0x09, 0x2A)]


def test_slow_messages():
    assert update.build_prepare(0x01020304, 1, update.USE_SLOW) == bytes.fromhex("00" "0403020100000000" "0400" "01")
    assert update.build_simple_enter() == b"\0\0"
    assert update.build_simple_prepare(0x01020304) == bytes.fromhex("01" "0403020100000000" "0400" "00")
    assert update.build_slow_block(5, b"data") == bytes.fromhex("00" "05000000" "0400") + b"data"
    assert update.build_simple_start(b"m" * 16) == b"\0" + b"m" * 16
    assert update.parse_slow_size(bytes.fromhex("00e803")) == 1000
    assert update.parse_slow_reply(bytes.fromhex("00ffffffff")) == -1
    assert update.parse_slow_reply(bytes.fromhex("f007000000")) == 7
    for reply in ("f1ffffffff", "ed", ""):
        with pytest.raises(UpdateError, match="could not store"):
            update.parse_slow_reply(bytes.fromhex(reply))
    for reply in ("00", "000000", "00ffff"):
        with pytest.raises(UpdateError, match="cannot work"):
            update.parse_slow_size(bytes.fromhex(reply))


@pytest.mark.parametrize("reply, way", [
    ("000200", (update.USE_PACKETS, 1)), ("000700", (update.USE_PACKETS, 1)), ("000400", (update.USE_SLOW, 1)),
    ("00060003", (update.USE_SLOW, 3)), ("00040003", (update.USE_SLOW, 3)),
])
def test_way_to_send(reply, way):
    assert update.parse_enter(bytes.fromhex(reply)) == way


@pytest.mark.parametrize("reply", ["000100", "000000", "00", "00020003"])
def test_ways_that_are_not_supported(reply):
    with pytest.raises(update.NotOfferedError):
        update.parse_enter(bytes.fromhex(reply))


def test_tar_is_laid_out_like_assistants(air_unit):
    package, target = air_unit[1], io.BytesIO()
    size = update.write_tar(package, target)
    data = target.getvalue()
    padded = [-(-file.size // 512) * 512 + 512 for file in package.files]
    assert len(data) == size == sum(padded) + 1024 and data[-1024:] == bytes(1024)
    assert data[257:262] == b"ustar" and data[:13] == b"za530.cfg.sig" and data[100:107] == b"0000777"
    assert list(simulator._unpack(data)) == [file.name for file in package.files]


def test_air_unit_update(air_unit, tmp_path):
    unit, package = air_unit
    steps = install(unit, package, serial="DEMO0000000000")
    prepared = struct.pack("<BQHB", 0, package.size, 4, 1)
    assert update_commands(unit) == [(0x83, b"\4"), (0x84, prepared), (0x85, bytes(16)), (0x41, b"\4")]
    assert {p.receiver for p in unit.received if p.command in (0x83, 0x84, 0x85, 0x41, 0x09)} == {simulator.AIR_UNIT}
    assert unit.update_files[AIR_UNIT_FILE] == (tmp_path / AIR_UNIT_FILE).read_bytes() and unit.updated
    # The config arrives too, so it names the new release.
    assert connected.read(Device(unit))[1] == "01.00.1700" and Device(unit).info().firmware == "10.00.18.08"
    percents = [percent for text, percent in steps if text == "Sending"]
    assert percents == sorted(percents) and percents[-1] == 100


@pytest.mark.parametrize("ways", [simulator.SLOW, 0])
def test_air_unit_pro_update(tmp_path, ways):
    simulator.write_version(tmp_path, "za5305")
    unit, package = SimulatedGoggles(board=b"za5305 Ver.A"), update.load_package(tmp_path)
    unit.ways, unit.simple_version = ways, 0x0A001118
    install(unit, package)
    assert unit.updated and Device(unit).info().firmware == "10.00.17.24"


@pytest.mark.parametrize("board, product", [(b"za530 Ver.A", "za5305"), (b"za5305 Ver.A", "za530")])
def test_firmware_of_the_other_air_unit_is_refused(tmp_path, board, product):
    simulator.write_version(tmp_path, product)
    unit = SimulatedGoggles(board=board)
    with pytest.raises(UpdateError):
        install(unit, update.load_package(tmp_path))
    assert update_commands(unit) == []


def test_air_unit_that_takes_packets(air_unit):
    unit, package = air_unit
    unit.ways = simulator.PACKETS
    install(unit, package)
    assert list(unit.update_files) == [file.name for file in package.files] and unit.updated
    assert all(p.command != 0x09 for p in unit.received)


def test_every_slow_packet_is_answered(air_unit):
    unit, package = air_unit
    install(unit, package)
    blocks = [p for p in unit.received if p.command == 0x09]
    assert [struct.unpack_from("<I", p.payload, 1)[0] for p in blocks] == list(range(len(blocks)))
    assert {p.flags for p in blocks} == {NEEDS_REPLY}


def test_simple_way_if_the_device_refuses_assistants(simple_unit, tmp_path):
    unit, package = simple_unit
    install(unit, package, serial="DEMO0000000000")
    assert [command for command, _ in update_commands(unit)] == [0x83, 0x83, 0x84, 0x0A, 0x41]
    # Only the module is sent, not the config.
    assert unit.slow_data == (tmp_path / AIR_UNIT_FILE).read_bytes() and unit.updated
    assert Device(unit).info().firmware == "10.00.18.08"


def test_simple_way_is_only_for_air_units(goggles, package, monkeypatch):
    replace_replies(goggles, monkeypatch, x83=[b"\xe0"])
    with pytest.raises(UpdateError, match="refused to enter update mode, code 0xe0, restart it"):
        install(goggles, package)
    assert [command for command, _ in update_commands(goggles)] == [0x83]


def test_low_battery_does_not_try_the_simple_way(air_unit):
    unit, package = air_unit
    unit.battery_low = True
    with pytest.raises(UpdateError, match="battery is too low"):
        install(unit, package)
    assert [command for command, _ in update_commands(unit)] == [0x83]


def test_simple_way_gets_only_the_last_block_of_a_burst_answered(simple_unit):
    unit, package = simple_unit
    install(unit, package)
    blocks = [p for p in unit.received if p.command == 0x09]
    assert [struct.unpack_from("<I", p.payload, 1)[0] for p in blocks] == list(range(220))
    assert [bool(p.flags) for p in blocks[:33]] == [False] * 31 + [True, False] and blocks[-1].flags == NEEDS_REPLY


@pytest.mark.parametrize("loss", [0.02, 0.2])
def test_simple_blocks_are_sent_again(simple_unit, tmp_path, loss):
    unit, package = simple_unit
    chance = random.Random(4)
    unit.lose = lambda number: chance.random() < loss
    install(unit, package, stall=0.5)
    assert unit.slow_data == (tmp_path / AIR_UNIT_FILE).read_bytes() and unit.updated


def test_slow_blocks_are_sent_again(air_unit):
    unit, package = air_unit
    chance = random.Random(4)
    unit.lose = lambda number: chance.random() < 0.05
    install(unit, package, stall=0.3)
    assert list(unit.update_files) == [file.name for file in package.files] and unit.updated


@pytest.mark.parametrize("ways", [simulator.SLOW, 0])
def test_air_unit_that_stops_taking_blocks(air_unit, ways):
    unit, package = air_unit
    unit.ways, unit.lose = ways, lambda number: number == 100
    with pytest.raises(UpdateError, match="stopped taking.*nothing was installed") as e:
        install(unit, package)
    assert not e.value.started and all(p.command not in (0x0A, 0x85) for p in unit.received)


def test_air_unit_without_any_known_way(simple_unit, monkeypatch):
    unit, package = simple_unit
    monkeypatch.setattr(unit, "_answer_simple_update", lambda command, payload: b"\0\1\0")
    with pytest.raises(UpdateError, match="does not take updates this way"):
        install(unit, package)


def test_air_unit_downgrade_is_blocked(air_unit):
    unit, package = air_unit
    unit.config = DOWNGRADE
    with pytest.raises(UpdateError, match="going back"):
        install(unit, package)
    assert all(p.command in (0x01, 0x32, 0x4F) for p in unit.received)


@pytest.mark.parametrize("version, done", [(0x0A001208, True), (None, False)])
def test_simple_update_that_restarts_without_reports(simple_unit, monkeypatch, version, done):
    unit, package = simple_unit
    unit.simple_version, unit.restart_after = version, 1
    report = unit._report
    monkeypatch.setattr(unit, "_report", lambda: None if unit.restarts else report())
    installer = Installer(unit, silence=0.4, stall=0.3, reconnect=lambda: iter([unit]), settle=0.05)
    if done:
        installer.install(package)
    else:
        with pytest.raises(UpdateError, match="stopped reporting"):
            installer.install(package)
    assert unit.restarts == 1
