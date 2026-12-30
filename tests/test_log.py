import base64
import json

import pytest

from openfpvassistant import account, activation_server, log, login
from openfpvassistant.activator import Activator
from openfpvassistant.duml import Address, Packet
from openfpvassistant.simulator import SimulatedGoggles, SimulatedServer

SERIAL = "PRIVATESERIAL1"
USER_ID = "1234567890123"


def text():
    return "\n".join(entry["text"] for entry in log.entries())


def forms(value):
    raw = value.encode()
    return value, raw.hex(), raw.hex(" "), base64.b64encode(raw).decode()


def test_activation_leaves_out_private_values():
    goggles = SimulatedGoggles(False, SERIAL.encode(), b"zv300 gl Ver.A")
    server = SimulatedServer()
    Activator(goggles, server, 0.05, 0.05).activate(USER_ID)
    shown = text()
    assert "sent version request" in shown and "got activation push" in shown and "starts with 0x35" in shown
    for value in (*forms(SERIAL), *forms(USER_ID)):
        assert value not in shown


def test_sign_in_leaves_out_private_values(serve, monkeypatch):
    reply = json.dumps({"code": 0, "data": {"user_id": USER_ID, "token": "login-token"}}).encode()
    address, requests = serve(lambda *args: (200, {}, reply))
    login.sign_in("pilot@example.com", "hunter2-password", "the-device-id", b"the-login-key", None, address)
    shown = text()
    assert "/apis/apprest/v1/user_login with areaCode, userName, password" in shown and "code 0" in shown
    private = ("pilot", "hunter2", "the-device-id", "the-login-key", "login-token", USER_ID)
    assert len(requests) == 2 and not any(value in shown for value in private)


def test_activation_request_is_logged_without_its_body(serve):
    address, _ = serve(lambda *args: (200, {}, b"private-reply"))
    activation_server.ActivationServer(address, b"the-key").post(b"private-body", {"X-Sign": "private-header"})
    assert "12 bytes" in text() and "private" not in text() and "the-key" not in text()


def test_known_private_values_are_replaced(monkeypatch):
    monkeypatch.setattr(account, "saved_user_id", lambda: USER_ID)
    account.current_user_id()
    log.add("error", f"refused {USER_ID}")
    assert text() == "refused [hidden]"


@pytest.mark.parametrize("command", [0x32, 0x77])
def test_contents_of_other_messages_are_left_out(command):
    log.packet("got", Packet(Address(0x1C, 4), Address(0x0A, 1), 1, 0, 0, command, b"\x33" + SERIAL.encode()))
    assert SERIAL.encode().hex(" ") not in text() and "15 bytes" in text()


def test_entries_after_and_limit():
    for number in range(log.KEPT + 5):
        log.add("app", str(number))
    kept = log.entries()
    assert len(kept) == log.KEPT and kept[-1]["text"] == str(log.KEPT + 4)
    assert log.entries(kept[-2]["id"]) == [kept[-1]]
