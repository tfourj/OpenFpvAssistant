import json
import socket

import pytest

from opendjiassistant import cli, device, transport
from opendjiassistant.activation import ActivationError
from opendjiassistant.activator import Activator
from opendjiassistant.device import DeviceError
from opendjiassistant.simulator import ACTIVATION, REFUSED, SimulatedGoggles, SimulatedServer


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


def test_answers_pushes_that_want_a_reply():
    pretend = goggles()
    activator(pretend).activate("12345")
    replies = [p for p in pretend.received if p.is_reply]
    assert [(p.sequence, p.payload) for p in replies] == [(1, b"\0"), (2, b"\0"), (3, b"\0")]


def test_reads_packets_that_arrive_together():
    pretend = goggles()

    def read(timeout):
        data, pretend._replies = b"".join(pretend._replies), []
        return data

    pretend.read = read
    assert activator(pretend).activate("12345").activated


def test_refuses_anything_real():
    class Real(SimulatedGoggles):
        pass

    class RealServer(SimulatedServer):
        pass

    for pair in ((Real(), SimulatedServer()), (object(), SimulatedServer()), (goggles(), RealServer())):
        with pytest.raises(TypeError, match="only works with simulated"):
            Activator(*pair)


@pytest.mark.parametrize("pretend, message", [
    (goggles(activated=True), "already activated"),
    (goggles(board=b"zv902 gl Ver.A"), "not known for zv902"),
])
def test_stops_before_sending_anything(pretend, message):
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
    with pytest.raises(DeviceError, match="still report not activated"):
        activator(pretend).activate("12345")


def test_command(capsys):
    assert cli.main(["activate"]) == 1
    assert "not supported yet" in capsys.readouterr().err
    assert cli.main(["activate", "--demo"]) == 0
    assert "pretend zv300 is activated" in capsys.readouterr().out
