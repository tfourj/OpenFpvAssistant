import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from openfpvassistant import releases
from openfpvassistant.releases import ReleaseError


def tags(*names):
    return [{"tag_name": name, "prerelease": "-" in name, "draft": False} for name in names]


def test_order():
    betas = ["v1.0.0-alpha1", "v1.0.0-beta2", "v1.0.0-rc1", "v1.0.0-rc2", "v1.0.0-rc10"]
    ordered = ["v0.9.9", *betas, "v1.0.0", "v1.0.10"]
    assert sorted(reversed(ordered), key=releases.parse_tag) == ordered
    for tag in ("1.0.0", "v1.0", "v1.0.0-rc", "v1.0.0-test1", "v1.0.0/../x", "v١.0.0", None, 5):
        assert releases.parse_tag(tag) is None


@pytest.mark.parametrize("current, names, stable, beta", [
    ("v1.0.0", ["v1.1.0-rc1", "v1.0.0"], None, "v1.1.0-rc1"),
    ("v1.0.0", ["v1.0.2", "v1.1.0-rc1", "v1.0.10"], "v1.0.10", "v1.1.0-rc1"),
    ("v1.1.0-rc1", ["v1.1.0", "v1.1.0-rc2"], "v1.1.0", "v1.1.0"),
    ("v1.1.0-rc1", ["v1.0.0", "v1.1.0-rc1"], None, None),
    ("v1.0.0", ["latest", "v0.9.0"], None, None), ("v1.0.0", [], None, None),
])
def test_newer_version(current, names, stable, beta):
    assert releases.find_newer(tags(*names), False, current) == stable
    assert releases.find_newer(tags(*names), True, current) == beta


def test_marks_from_github_count():
    marked = [{"tag_name": "v2.0.0", "prerelease": True}, {"tag_name": "v3.0.0", "draft": True}, None, {}]
    assert releases.find_newer(marked, False, "v1.0.0") is None
    assert releases.find_newer(marked, True, "v1.0.0") == "v2.0.0"


@pytest.fixture
def github(monkeypatch):
    reply = {"status": 200, "body": b"[]"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            reply["path"], reply["agent"] = self.path, self.headers["User-Agent"]
            self.send_response(reply["status"])
            self.send_header("Content-Length", str(len(reply["body"])))
            self.end_headers()
            self.wfile.write(reply["body"])

    server = HTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    monkeypatch.setattr(releases, "API", f"http://127.0.0.1:{server.server_address[1]}")
    yield reply
    server.shutdown()
    server.server_close()


def test_check(github):
    github["body"] = json.dumps(tags("v999.0.0", "v999.1.0-rc1")).encode()
    assert releases.check() == "v999.0.0" and releases.check(True) == "v999.1.0-rc1"
    assert github["path"].startswith("/repos/tfourj/OpenFpvAssistant/releases")
    assert github["agent"] == "OpenFpvAssistant"


@pytest.mark.parametrize("status, body, message", [
    (404, b"{}", "no public releases"), (403, b"{}", "HTTP 403"), (200, b"{}", "unknown reply"),
    (200, b"<html>", "unknown reply"),
])
def test_check_errors(github, status, body, message):
    github.update(status=status, body=body)
    with pytest.raises(ReleaseError, match=message):
        releases.check()


def test_without_a_connection(monkeypatch):
    monkeypatch.setattr(releases, "API", "http://127.0.0.1:9")
    with pytest.raises(ReleaseError, match="cannot reach GitHub"):
        releases.check()
