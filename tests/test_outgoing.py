import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from openfpvassistant import account, activation_server, cli, firmware, outgoing, releases
from openfpvassistant.activation import ActivationError
from openfpvassistant.activation_server import DJI, ActivationServer
from openfpvassistant.settings import Settings


def choose(**values):
    outgoing.choose(outgoing.DEFAULTS | values)


@pytest.fixture
def proxy(monkeypatch):
    """A proxy that refuses to connect anywhere and keeps what it was asked for."""
    # The system says to use no proxy at all.
    monkeypatch.setenv("no_proxy", "*")
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_CONNECT(self):
            asked.append((self.command, self.path, dict(self.headers)))
            self.send_error(403)

        do_GET = do_CONNECT

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    choose(proxy=f"http://127.0.0.1:{server.server_address[1]}", user_agent="Pilot/1.0")
    yield asked
    server.shutdown()
    server.server_close()


def test_dji_and_github_are_only_reached_through_the_proxy(proxy):
    with pytest.raises(firmware.FirmwareError):
        firmware.fetch_releases("zv902", "KEY")
    with pytest.raises(releases.ReleaseError):
        releases.fetch(releases.REPO)
    with pytest.raises(ActivationError):
        ActivationServer(DJI, b"key").post(b"data=x", {})
    hosts = [firmware.HOST, releases.API, DJI]
    assert [(command, path) for command, path, _ in proxy] == [
        ("CONNECT", host.removeprefix("https://") + ":443") for host in hosts
    ]
    # The proxy only learns the host. The rest is encrypted.
    assert not any("Pilot" in str(headers) for _, _, headers in proxy)


def test_plain_requests_use_the_proxy_too(proxy):
    with pytest.raises(urllib.error.HTTPError):
        outgoing.open_request("http://example.com/file", 5)
    assert [(command, path) for command, path, _ in proxy] == [("GET", "http://example.com/file")]


def test_a_proxy_that_is_gone_is_not_skipped(serve, monkeypatch):
    monkeypatch.setenv("no_proxy", "*")
    address, requests = serve(lambda *args: (200, {}, b"{}"))
    choose(proxy="http://127.0.0.1:1")
    with pytest.raises(urllib.error.URLError):
        outgoing.open_request(urllib.request.Request(address, b"x"), 5)
    assert requests == []


def test_a_test_server_on_this_computer_needs_no_proxy(serve):
    address, requests = serve(lambda *args: (200, {}, b"{}"))
    choose(proxy="http://127.0.0.1:1")
    assert ActivationServer(address, b"key").post(b"data=x", {}) == b"{}"
    assert [path for path, _ in requests] == [activation_server.PATH]


def test_user_agent(serve):
    sent = []

    def answer(body, headers):
        sent.append(headers.get_all("User-Agent"))
        return 200, {}, b""

    address, _ = serve(answer)
    request = urllib.request.Request(address, b"x", {"User-Agent": "OpenFpvAssistant"})
    outgoing.open_request(request, 5).close()
    outgoing.open_request(urllib.request.Request(address, b"x"), 5).close()
    choose(user_agent="Pilot/1.0")
    outgoing.open_request(request, 5).close()
    outgoing.open_request(urllib.request.Request(address, b"x"), 5).close()
    assert sent == [["OpenFpvAssistant"], [outgoing.USER_AGENT], ["Pilot/1.0"], ["Pilot/1.0"]]


@pytest.mark.parametrize("text, address", [
    ("", None), (" 127.0.0.1:8080 ", "http://127.0.0.1:8080"),
    ("http://proxy.example:3128/", "http://proxy.example:3128"), ("[::1]:8080", "http://[::1]:8080"),
])
def test_proxy_addresses(text, address):
    assert outgoing.check_proxy(text) == address


@pytest.mark.parametrize("text", [
    "127.0.0.1", "host:0", "host:65536", "socks5://host:1", "https://host:1", "me:secret@host:1", "host:1/x", "a b:1",
])
def test_bad_proxy_addresses(text):
    with pytest.raises(outgoing.RequestError, match="HTTP proxy"):
        outgoing.check_proxy(text)


@pytest.mark.parametrize("text", ["a\r\nX: y", "é", "x" * 257])
def test_bad_user_agents(text):
    with pytest.raises(outgoing.RequestError):
        outgoing.check_user_agent(text)


def test_choices_from_the_page_are_used_and_removed(client):
    def send(name, value):
        status, body = client(f"/api/settings/{name}", "POST", json.dumps({"value": value}))
        return status, json.loads(body)

    assert send("user_agent", " Pilot/1.0 ")[1]["user_agent"] == "Pilot/1.0"
    assert send("proxy", "127.0.0.1:8080")[1]["proxy"] == "http://127.0.0.1:8080"
    assert client("/api/settings/new_device_id/on", "POST")[0] == 200
    chosen = {"user_agent": "Pilot/1.0", "proxy": "http://127.0.0.1:8080", "new_device_id": True}
    assert outgoing.chosen() == chosen
    assert send("proxy", "nonsense")[0] == 502 and send("proxy", 5)[0] == 502
    assert outgoing.chosen() == chosen
    assert send("proxy", "")[1]["proxy"] is None and outgoing.chosen()["proxy"] is None


def test_commands_use_the_saved_choices(capsys):
    Settings(account.settings_file()).set("user_agent", "Pilot/1.0")
    assert cli.main(["sign-out"]) == 0
    assert outgoing.chosen()["user_agent"] == "Pilot/1.0"


def test_damaged_choices_are_ignored(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"proxy": "socks5://x:1", "user_agent": "a\\nb", "new_device_id": 1}')
    values = Settings(str(path)).get()
    assert {name: values[name] for name in outgoing.DEFAULTS} == outgoing.DEFAULTS
