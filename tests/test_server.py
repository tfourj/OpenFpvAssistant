import http.client
import json
import threading
import time

import pytest

from opendjiassistant import account, firmware, login, signing
from opendjiassistant.server import App, make_server


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(signing, "read_signing_value", lambda path=None: "KEY")
    app = App(str(tmp_path), demo=True)
    server, url = make_server(app)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    token = url.split("#")[1]

    def request(path, method="GET", body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        connection.request(method, path, body, headers={"X-Token": token} | headers)
        reply = connection.getresponse()
        return reply.status, reply.read()

    request.app = app
    yield request
    server.shutdown()
    server.server_close()


def test_page_and_device(client):
    assert client("/")[0] == 200
    status, body = client("/api/device")
    assert status == 200 and json.loads(body)["device"]["product"] == "zv902"


@pytest.mark.parametrize("headers", [{"X-Token": ""}, {"X-Token": "wrong"}, {"Host": "evil.example"}])
def test_other_sites_are_refused(client, headers):
    assert client("/api/device", **headers)[0] == 403
    assert client("/api/firmware/zv902/download/01.00.1600", "POST", **headers)[0] == 403


def test_download_needs_post(client):
    assert client("/api/firmware/zv902/download/01.00.1600")[0] == 404


def test_failed_download_is_reported(client, monkeypatch):
    def fail(*args):
        raise firmware.FirmwareError("no luck")

    monkeypatch.setattr(firmware, "download", fail)
    assert client("/api/firmware/zv902/download/01.00.1600", "POST")[0] == 200
    for _ in range(100):
        job = json.loads(client("/api/job")[1])
        if job["state"] != "running":
            break
        time.sleep(0.01)
    assert (job["state"], job["error"]) == ("failed", "no luck")


VALUES = json.dumps({"account": "a@example.com", "password": "hunter2"})


def test_sign_in_and_out(client, monkeypatch):
    client.app.demo = False
    saved = {}
    monkeypatch.setattr(account, "sign_in", lambda name, password, service: saved.update(id="1", sent=(name, password)))
    monkeypatch.setattr(account, "sign_out", saved.clear)

    def current(service):
        if saved:
            return "private-id", "app"
        raise account.AccountError("not signed in")

    monkeypatch.setattr(account, "current_user_id", current)
    assert client("/api/account") == (200, b'{"source": null}')
    assert client("/api/account/sign-in", "POST", VALUES) == (200, b'{"source": "app"}')
    assert saved["sent"] == ("a@example.com", "hunter2")
    assert client("/api/account") == (200, b'{"source": "app"}')
    assert client("/api/account/sign-out", "POST") == (200, b'{"source": null}')


def test_refused_sign_in_is_reported(client, monkeypatch):
    client.app.demo = False

    def refuse(*args):
        raise login.LoginError("wrong password")

    monkeypatch.setattr(account, "sign_in", refuse)
    assert client("/api/account/sign-in", "POST", VALUES) == (502, b'{"error": "wrong password"}')


def test_demo_sign_in_contacts_nobody(client, monkeypatch, account_file):
    monkeypatch.setattr(account, "sign_in", None)
    assert client("/api/account/sign-in", "POST", VALUES) == (200, b'{"source": "app"}')
    assert client("/api/account/sign-out", "POST") == (200, b'{"source": null}')
    assert not account_file.exists()


@pytest.mark.parametrize("body", [None, "", "[]", "{", '{"account": 1, "password": "x"}', "x" * 5000])
def test_bad_sign_in_requests(client, body):
    assert client("/api/account/sign-in", "POST", body)[0] == 502


def test_other_sites_cannot_sign_in(client):
    assert client("/api/account/sign-in", "POST", VALUES, **{"X-Token": "wrong"})[0] == 403
    assert client("/api/account/sign-in")[0] == 404
