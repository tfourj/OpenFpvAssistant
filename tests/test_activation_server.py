from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from openfpvassistant import activation_server
from openfpvassistant.activation import ActivationError
from openfpvassistant.activation_server import ActivationServer
from openfpvassistant.activator import Activator
from openfpvassistant.simulator import SERVER_KEY, SimulatedGoggles, SimulatedServer


def test_activates_through_a_local_server(serve, monkeypatch):
    # A proxy setting must not send the request somewhere else.
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.delenv("no_proxy", raising=False)
    pretend = SimulatedServer()
    address, requests = serve(lambda body, headers: (200, {}, pretend.post(body, headers)))
    goggles = SimulatedGoggles(activated=False, board=b"zv300 gl Ver.A")
    info = Activator(goggles, ActivationServer(address, SERVER_KEY), quiet=0.05).activate("12345")
    assert info.activated
    assert [path for path, _ in requests] == ["/api/v3/eagle/activation"]


@pytest.mark.parametrize("address", [
    "https://active.dji.com/",
    "https://active.dji.com:444",
    "https://user@active.dji.com",
    "https://active.dji.com.example.com",
    "http://active.dji.com",
    "https://127.0.0.1",
    "http://127.0.0.1@active.dji.com",
    "http://127.0.0.1.example.com",
    "http://localhost:80",
])
def test_only_accepts_dji_and_this_computer(address):
    with pytest.raises(ValueError, match="only go to DJI"):
        ActivationServer(address, b"key")


@pytest.mark.parametrize("status", [302, 307, 403, 500])
def test_errors_and_redirects_are_not_followed_or_repeated(serve, status):
    other, others = serve(lambda *args: (200, {}, b"{}"))
    address, requests = serve(lambda *args: (status, {"Location": other}, b""))
    with pytest.raises(ActivationError, match=f"HTTP {status}") as error:
        ActivationServer(address, b"key").post(b"data=x", {})
    assert error.value.step == 2
    assert len(requests) == 1 and others == []


def test_unreachable_server():
    server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = server.server_address[1]
    server.server_close()
    with pytest.raises(ActivationError) as error:
        ActivationServer(f"http://127.0.0.1:{port}", b"key").post(b"data=x", {})
    assert error.value.step == 2


def test_large_reply(serve, monkeypatch):
    monkeypatch.setattr(activation_server, "MAX_REPLY", 10)
    address, _ = serve(lambda *args: (200, {}, b"x" * 11))
    with pytest.raises(ActivationError, match="larger"):
        ActivationServer(address, b"key").post(b"data=x", {})
