import http.client
import json
import threading
import time

import pytest

from opendjiassistant import firmware, signing
from opendjiassistant.server import App, make_server


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(signing, "read_signing_value", lambda path=None: "KEY")
    server, url = make_server(App(str(tmp_path), demo=True))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    token = url.split("#")[1]

    def request(path, method="GET", **headers):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        connection.request(method, path, headers={"X-Token": token} | headers)
        reply = connection.getresponse()
        return reply.status, reply.read()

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
