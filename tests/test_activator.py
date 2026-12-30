import base64
import json
import os
import socket
import stat
import time
from urllib.parse import parse_qs

import pytest

from openfpvassistant import account, activation, cli, connected, device, signing, transport
from openfpvassistant.activation import ActivationError
from openfpvassistant.activation_server import DJI, ActivationServer
from openfpvassistant.activator import Activator, BlockReader
from openfpvassistant.device import DeviceError
from openfpvassistant.duml import Decoder
from openfpvassistant.simulator import (
    ACTIVATION, AIR_UNIT_ACTIVATION, AIR_UNIT_RESTART, REFUSED, SimulatedGoggles, SimulatedServer,
)


def goggles(**values):
    return SimulatedGoggles(**{"activated": False, "board": b"zv300 gl Ver.A"} | values)


def activator(device, server=None):
    return Activator(device, server or SimulatedServer(), wait=0.05, quiet=0.05)


def actions(device):
    """The first payload byte of every activation packet sent, without replies and status reads."""
    sent = [p for p in device.received if p.command == 0x32 and not p.is_reply]
    assert all(p.receiver == ACTIVATION and p.flags == 0x42 for p in sent)
    return [p.payload[0] for p in sent if p.payload[0] != 0x31]


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("an activation test used the network or USB")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(transport, "find_ports", refuse)
    monkeypatch.setattr(device, "find_ports", refuse)


def test_activates():
    pretend, server, steps = goggles(), SimulatedServer(), []
    info = activator(pretend, server).activate("12345", steps.append)
    assert info.activated and info.product == "zv300"
    assert actions(pretend) == [0x35, 0x37, 0x37]
    assert len(server.received) == 1
    assert steps[-1] == "Writing block 2 of 2"


def test_answers_pushes_that_want_a_reply(monkeypatch):
    pretend = goggles()
    monkeypatch.setattr(pretend, "push_flags", 0x42)
    activator(pretend).activate("12345")
    replies = [p for p in pretend.received if p.is_reply]
    assert [(p.sequence, p.payload) for p in replies] == [(2, b"\0"), (3, b"\0")]


def test_reads_packets_that_arrive_together():
    pretend = goggles()

    def read(timeout):
        data, pretend._replies = b"".join(pretend._replies), []
        return data

    pretend.read = read
    assert activator(pretend).activate("12345").activated


def test_never_mixes_real_and_pretend():
    class Subclass(SimulatedGoggles):
        pass

    real = object.__new__(transport.BulkTransport)
    dji, local = ActivationServer(DJI, b"key"), ActivationServer("http://127.0.0.1:1", b"key")
    refused = [(real, local), (real, SimulatedServer()), (goggles(), dji), (Subclass(), dji), (object(), dji)]
    for pair in refused:
        with pytest.raises(TypeError, match="real devices need DJI's server"):
            Activator(*pair)
    Activator(real, dji)


def test_sends_what_assistant_sends():
    server = SimulatedServer()
    activator(goggles(), server).activate("12345")
    data = parse_qs(server.received[0][0].decode())["data"][0]
    sent = activation.decode_message(activation.decode_message(base64.b64decode(data))[7][0])
    assert [sent[n] for n in range(2, 8)] == [
        [b"12345"], [135], [156], [b"01.00.0700"], [b"2.1.43.0"], [b"zv300_gl"],
    ]


def test_refuses_other_goggles_than_confirmed():
    pretend, server = goggles(), SimulatedServer()
    with pytest.raises(DeviceError, match="not the device"):
        activator(pretend, server).activate("12345", serial="OTHER")
    assert actions(pretend) == [] and server.received == []


def test_an_unreadable_release_is_sent_like_assistant_does():
    pretend, server = goggles(), SimulatedServer()
    answer = pretend._answer
    pretend._answer = lambda p: REFUSED if p.command == 0x4F else answer(p)
    assert activator(pretend, server).activate("12345").activated
    data = parse_qs(server.received[0][0].decode())["data"][0]
    assert b"00.00.0000" in base64.b64decode(data)


@pytest.mark.parametrize("activated, message", [(True, "already activated"), (False, "not known for zv300")])
def test_stops_before_sending_anything(monkeypatch, activated, message):
    monkeypatch.delitem(activation.PRODUCT_TYPES, "zv300")
    pretend = goggles(activated=activated)
    with pytest.raises(DeviceError, match=message):
        activator(pretend).activate("12345")
    assert actions(pretend) == []


def test_bad_user_id_sends_nothing():
    pretend = goggles()
    with pytest.raises(ValueError):
        activator(pretend).activate("")
    assert pretend.received == []


def test_goggles_that_do_not_ask():
    pretend = goggles()
    pretend._replies.clear()
    with pytest.raises(DeviceError, match="did not ask"):
        activator(pretend).activate("12345")
    assert actions(pretend) == []


def test_goggles_that_send_no_blocks():
    pretend, server = goggles(), SimulatedServer()
    accept = pretend._answer_activation
    pretend._answer_activation = lambda p: b"\0" if p[0] == 0x35 else accept(p)
    with pytest.raises(ActivationError) as error:
        activator(pretend, server).activate("12345")
    assert error.value.step == 1 and server.received == []


@pytest.mark.parametrize("status", [401, 500])
def test_server_refusal_writes_nothing(status):
    pretend = goggles()
    with pytest.raises(ActivationError, match=f"status {status}") as error:
        activator(pretend, SimulatedServer(status)).activate("12345")
    assert error.value.step == 2
    assert actions(pretend) == [0x35] and not pretend.activated


def test_wrong_signature_is_refused():
    assert json.loads(SimulatedServer().post(b"data=AAAA", {"Signature": "wrong"})) == {"status": 403}


def test_stops_at_the_first_refused_block():
    pretend = goggles()
    pretend._accept_block = lambda payload: REFUSED
    with pytest.raises(ActivationError, match="0xe0") as error:
        activator(pretend).activate("12345")
    assert error.value.step == 5
    assert actions(pretend) == [0x35, 0x37] and not pretend.activated


def test_checks_the_status_afterwards():
    pretend = goggles()
    pretend._accept_block = lambda payload: b"\0"
    with pytest.raises(DeviceError, match="still reports not activated"):
        activator(pretend).activate("12345")


@pytest.mark.parametrize("board, module, sent, package", [
    (b"zv902 gl Ver.A", ACTIVATION, [153, 156, b"zv902_gl"], b"01.00.0700"),
    # The Air Unit does not tell its release.
    (b"za530 Ver.A", AIR_UNIT_ACTIVATION, [140, 136, b"za530"], b"00.00.0000"),
    (b"za5305 Ver.A", AIR_UNIT_ACTIVATION, [141, 136, b"za5305"], b"00.00.0000"),
])
def test_activates_other_devices(board, module, sent, package):
    pretend, server = goggles(board=board), SimulatedServer()
    assert activator(pretend, server).activate("12345").activated
    packets = [p for p in pretend.received if p.command == 0x32 and not p.is_reply]
    assert {p.receiver for p in packets} == {module} and [p.payload[0] for p in packets if p.payload[0] != 0x31] == [
        0x35, 0x37, 0x37,
    ]
    data = parse_qs(server.received[0][0].decode())["data"][0]
    message = activation.decode_message(activation.decode_message(base64.b64decode(data))[7][0])
    assert [message[n][0] for n in (3, 4, 7)] == sent and message[5] == [package]


@pytest.mark.parametrize("board", [b"za530 Ver.A", b"za5305 Ver.A"])
def test_only_air_units_are_restarted(board):
    unit, other = goggles(board=board), goggles(board=b"zv902 gl Ver.A")
    for pretend in (unit, other):
        activator(pretend).activate("12345")
    assert unit.told_to_restart and unit.received[-1].receiver == AIR_UNIT_RESTART
    assert (unit.received[-1].command, unit.received[-1].payload) == (0x0B, bytes(14))
    assert all(p.command != 0x0B for p in other.received)


def test_refused_block_does_not_restart():
    pretend = goggles(board=b"za530 Ver.A")
    pretend._accept_block = lambda payload: REFUSED
    with pytest.raises(ActivationError):
        activator(pretend).activate("12345")
    assert not pretend.told_to_restart


@pytest.mark.parametrize("product", ["zv902", "za530", "za5305"])
def test_command_can_pretend_every_device(capsys, product):
    assert cli.main(["activate", "--demo", product]) == 0
    assert f"pretend {product} is activated" in capsys.readouterr().out


def test_command(capsys):
    assert cli.main(["activate", "--demo"]) == 0
    assert "pretend zv300 is activated" in capsys.readouterr().out


def test_block_reader_sends_one_answer_and_no_replies():
    pretend = goggles()
    info, _, blocks = BlockReader(pretend, wait=0.05, quiet=0.05).read_blocks("12345")
    assert list(blocks) == [4, 5]
    assert actions(pretend) == [0x35]
    assert not any(p.is_reply for p in pretend.received)
    assert not info.activated and not pretend.activated


@pytest.mark.parametrize("answer", [None, REFUSED])
def test_block_reader_never_repeats_the_answer(answer, monkeypatch):
    pretend = goggles()
    accept = pretend._answer_activation
    pretend._answer_activation = lambda p: REFUSED if p[0] == 0x35 else accept(p)
    if answer is None:
        send = pretend.write
        monkeypatch.setattr(pretend, "write", lambda d: (send(d), pretend._replies.clear() if d[11] == 0x35 else 0))
        monkeypatch.setattr(BlockReader, "_wait", lambda self, sent, timeout: device.Device._wait(self, sent, 0.05))
    with pytest.raises(DeviceError):
        BlockReader(pretend, wait=0.05, quiet=0.05).read_blocks("12345")
    assert actions(pretend) == [0x35]


def test_blocks_command_hides_values(monkeypatch, capsys):
    pretend = goggles()
    monkeypatch.setattr(account, "read_user_id", lambda path: "1234567890")
    monkeypatch.setattr(cli, "use_connected", lambda kind, action, *port: action(kind(pretend, wait=0.05, quiet=0.05)))
    assert cli.main(["activate", "--blocks"]) == 0
    out = capsys.readouterr().out
    assert "Blocks: 2" in out and "serial number at 6" in out and "Activated: no" in out
    assert "1234567890" not in out and "DEMO" not in out
    assert actions(pretend) == [0x35]


@pytest.fixture
def real(monkeypatch):
    """Run the real command with pretend goggles and a pretend server behind it."""
    pretend, server = goggles(), SimulatedServer()
    monkeypatch.setattr(signing, "read_activation_key", lambda path: server.key)
    monkeypatch.setattr(account, "read_user_id", lambda path: "1234567890")
    def use(kind, action, *port):
        pretend.ask()
        return action(kind(pretend))

    monkeypatch.setattr(connected, "use_connected", use)
    monkeypatch.setattr(connected, "ActivationServer", lambda address, key: server if address == DJI else None)
    monkeypatch.setattr(connected, "BlockReader", lambda device: BlockReader(device, 0.05, 0.05))
    monkeypatch.setattr(connected, "Activator", lambda device, server: Activator(device, server, 0.05, 0.05))
    return pretend, server


@pytest.mark.parametrize("typed", ["", "y", "yes", "Activate"])
def test_real_command_needs_the_word(real, monkeypatch, capsys, typed):
    monkeypatch.setattr("builtins.input", lambda text: typed)
    assert cli.main(["activate"]) == 0
    assert "nothing was sent to DJI" in capsys.readouterr().out
    assert actions(real[0]) == [] and real[1].received == []


def test_real_command_activates_once(real, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda text: "activate")
    assert cli.main(["activate"]) == 0
    out = capsys.readouterr().out
    assert "Firmware: 01.00.0700" in out and "reports that it is activated" in out
    assert "1234567890" not in out and "DEMO0000000000" not in out
    assert real[0].activated and len(real[1].received) == 1
    assert not os.path.exists(account.reply_file())


@pytest.mark.parametrize("board, warned", [(b"zv300 gl Ver.A", False), (b"za530 Ver.A", True)])
def test_real_command_tells_if_it_was_never_tried(monkeypatch, capsys, real, board, warned):
    real[0].board = board
    if warned:
        monkeypatch.setattr(real[0], "is_air_unit", True)
        monkeypatch.setattr(real[0], "_updater", device.AIR_UNIT.firmware)
        monkeypatch.setattr(real[0], "_activation", AIR_UNIT_ACTIVATION)
    monkeypatch.setattr("builtins.input", lambda text: "")
    assert cli.main(["activate"]) == 0
    assert ("Nobody has tried an activation" in capsys.readouterr().out) == warned


def test_real_command_keeps_the_reply_when_a_write_fails(real, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda text: "activate")
    real[0]._accept_block = lambda payload: REFUSED
    assert cli.main(["activate"]) == 1
    captured = capsys.readouterr()
    assert "refused an activation block" in captured.err and account.reply_file() in captured.err
    assert stat.S_IMODE(os.stat(account.reply_file()).st_mode) == 0o600
    assert len(real[1].received) == 1


def test_real_command_without_goggles(real, monkeypatch, capsys):
    monkeypatch.setattr(connected, "use_connected", lambda kind, action, *port: None)
    assert cli.main(["activate"]) == 1
    assert "no DJI device is connected" in capsys.readouterr().err


def test_blocks_can_arrive_late():
    pretend, server = goggles(), SimulatedServer()
    read, held = pretend.read, []
    late = time.monotonic() + 0.3

    def slow_read(timeout):
        """Hold back the blocks, as the N3 does."""
        packets = Decoder().feed(read(timeout))
        held.extend(p for p in packets if p.payload[:1] == b"\x36")
        now = [p for p in packets if p.payload[:1] != b"\x36"]
        if time.monotonic() > late:
            now += held
            held.clear()
        return b"".join(p.pack() for p in now)

    pretend.read = slow_read
    assert Activator(pretend, server, 2.0, 0.05).activate("1234567890").activated
    assert len(server.received) == 1
