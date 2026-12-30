import pytest

from openfpvassistant import cli, connected, device, simulator
from openfpvassistant.device import Device, DeviceError, Listener, ReadCommand, parse_package
from openfpvassistant.duml import Packet
from openfpvassistant.simulator import ACTIVATION, ANY, SYSTEM, SimulatedGoggles


@pytest.mark.parametrize("activated", [True, False])
def test_reads_goggles(activated):
    info = Device(SimulatedGoggles(activated)).info()
    assert (info.product, info.firmware, info.activated) == ("zv902", "10.00.67.17", activated)
    assert info.serial == "DEMO0000000000"


def test_asks_the_right_modules_with_read_requests_only():
    goggles = SimulatedGoggles()
    Device(goggles).info()
    sent = [(p.receiver, p.flags, p.command_set, p.command, p.payload) for p in goggles.received]
    assert sent == [
        (ANY, 0x40, 0, 1, b""),
        (SYSTEM, 0x40, 0, 1, b""),
        (ACTIVATION, 0x42, 0, 0x32, bytes.fromhex("3131000000")),
    ]


def test_refuses_other_commands():
    goggles = SimulatedGoggles()
    with pytest.raises(TypeError):
        Device(goggles).request((0, 0x07, 0x40, b""))
    assert goggles.received == []


def test_silent_device():
    goggles = SimulatedGoggles()
    goggles.write = lambda data: None
    with pytest.raises(DeviceError, match="no reply"):
        Device(goggles).request(ReadCommand.VERSION, timeout=0.01)


def test_ignores_replies_to_other_requests():
    goggles = SimulatedGoggles()
    other = Packet(SYSTEM, device.PC, 999, 0x80, 0, 1, b"\0wrong")
    goggles._replies.append(other.pack())
    assert Device(goggles).info().product == "zv902"


def test_refused_activation_status_is_unknown():
    goggles = SimulatedGoggles()
    answer = goggles._answer
    goggles._answer = lambda p: b"\xe0" if p.command == 0x32 else answer(p)
    assert Device(goggles).info().activated is None


def test_reads_a_real_version_reply():
    payload = bytes.fromhex("00127a76393032 20676c205665722e3034 00 1143000a 1143000a 010000c0 00")
    assert device.parse_version(payload) == ("zv902 gl Ver.04", "10.00.67.17", "10.00.67.17")


@pytest.mark.parametrize("payload", [b"\0" * 10, b"\0\1" + b"\0" * 17 + b"\x20short"])
def test_unknown_activation_layout(payload):
    with pytest.raises(DeviceError):
        device.parse_activation(payload)


def test_reads_goggles_n3_that_are_not_activated():
    goggles = SimulatedGoggles(activated=False)
    answer = goggles._answer

    def answer_as_n3(packet):
        payload = answer(packet)
        return payload.replace(b"zv902", b"zv300") if packet.command == 1 else payload

    goggles._answer = answer_as_n3
    info = Device(goggles).info()
    assert (info.product, info.firmware, info.activated) == ("zv300", "10.00.67.17", False)


def test_reads_an_air_unit():
    unit = simulator.make_demo("za530")
    info = Device(unit).info()
    assert (info.product, info.firmware, info.activated) == ("za530", "10.00.16.02", False)
    asked = [(p.command, p.receiver) for p in unit.received]
    assert asked == [(1, device.ANY), (1, device.AIR_UNIT.firmware), (0x32, simulator.AIR_UNIT_ACTIVATION)]


def test_listens_without_answering():
    goggles = SimulatedGoggles(activated=False)
    info, pushed = Listener(goggles).listen(0.05)
    assert info.activated is False
    assert [p.payload[0] for p in pushed] == [0x33]
    assert [(p.command, p.is_reply) for p in goggles.received] == [(1, False), (1, False), (0x32, False)]
    assert goggles.received[-1].payload == bytes.fromhex("3131000000")


def test_listen_command_hides_private_values(monkeypatch, capsys):
    monkeypatch.setattr(cli, "listen_connected", lambda s: Listener(SimulatedGoggles(False)).listen(0.05))
    assert cli.main(["listen"]) == 0
    out = capsys.readouterr().out
    assert "action 0x33, activation request, nonce empty, serial number matches" in out
    assert "DEMO" not in out


def test_reads_the_installed_release():
    assert Device(SimulatedGoggles()).package("zv902") == "01.00.0700"
    reply = bytes.fromhex("00 04000000 00000000 00100001") + bytes(116)
    assert parse_package(reply) == "01.00.1600"


@pytest.mark.parametrize("reply", [b"\0", bytes(129), bytes([0, 4, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3])])
def test_refuses_a_short_release_reply(reply):
    with pytest.raises(DeviceError, match="too short"):
        parse_package(reply)


def test_package_reports_each_try():
    goggles, steps = SimulatedGoggles(), []
    Device(goggles).package("zv902", steps.append)
    assert steps == ["Asking for the installed firmware, try 1 of 3"]


def test_reads_the_installed_config_in_parts():
    goggles = SimulatedGoggles()
    goggles.config = simulator.make_config("zv902", "01.00.1600", 2, " " * 600)
    config = Device(goggles).installed("zv902")
    assert (config.product, config.version, config.rollback) == ("zv902", "01.00.1600", 2)
    parts = [p for p in goggles.received if p.command == 0x4F]
    assert len(parts) == -(-len(goggles.config) // 256) and {p.receiver for p in parts} == {SYSTEM}
    assert parts[1].payload == bytes.fromhex("01" "00010000" "00010000")


@pytest.mark.parametrize("config", [None, b"no xml", b"<dji></dji>", b"<dji>" + bytes(300_000)])
def test_installed_config_can_be_unknown(config):
    goggles = SimulatedGoggles()
    goggles.config = config
    assert Device(goggles).installed("zv902") is None


@pytest.mark.parametrize("reply", [b"\0", bytes(9), bytes([0, 5, 0, 0, 0, 0, 0, 0, 0, 1])])
def test_refuses_an_incomplete_config_part(reply):
    with pytest.raises(DeviceError):
        device.parse_config_part(reply)


@pytest.mark.parametrize("version, release", [("10.00.67.17", "01.00.1600"), ("10.00.60.01", None)])
def test_outdated_config_does_not_name_the_release(version, release):
    goggles = SimulatedGoggles()
    module = simulator.make_module(f"zv902_2805_v{version}_20261019.ar0.pro.fw.sig", b"x")
    goggles.config = simulator.make_config("zv902", "01.00.1600", modules=module)
    assert connected.read(Device(goggles))[1] == release
