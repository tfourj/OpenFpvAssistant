import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from openfpvassistant import log, releases, zadig


def release(tag, *names, **values):
    return {"tag_name": tag, "assets": [{"name": name} for name in names]} | values


FOUND = [release("v1.4.0"), release("b755", "zadig-2.6.exe"), release("v1.5.1", "notes.txt", "zadig-2.9.exe")]


@pytest.fixture
def github(monkeypatch):
    """Pretend to be GitHub, and Windows that trusts what starts with MZ."""
    state = {"releases": list(FOUND), "file": b"MZ new", "asked": [], "opened": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            state["asked"].append(self.path)
            listing = self.path.startswith("/repos/")
            body = json.dumps(state["releases"]).encode() if listing else state["file"]
            self.send_response(state.get("status", 200))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def check(path):
        with open(path, "rb") as f:
            if not f.read().startswith(b"MZ"):
                raise zadig.ZadigError("the signature of Zadig is not valid")

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    address = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setattr(releases, "API", address)
    monkeypatch.setattr(zadig, "DOWNLOADS", f"{address}/download")
    monkeypatch.setattr(zadig, "check_signature", check)
    monkeypatch.setattr(os, "startfile", lambda path, cwd: state["opened"].append((path, cwd)), raising=False)
    yield state
    server.shutdown()
    server.server_close()


def names():
    return sorted(os.listdir(zadig.folder())) if os.path.isdir(zadig.folder()) else []


def keep(name, data=b"MZ old"):
    os.makedirs(zadig.folder(), exist_ok=True)
    with open(os.path.join(zadig.folder(), name), "wb") as f:
        f.write(data)


def test_finds_the_newest():
    assert zadig.find_newest(FOUND) == ((2, 9), "v1.5.1", "zadig-2.9.exe")
    assert zadig.find_newest([*FOUND, release("v2", "zadig-2.10.exe")])[0] == (2, 10)
    odd = [
        None, {}, release("v3", "zadig-3.0.exe", draft=True), release("v3", "zadig-3.0.exe", prerelease=True),
        release("../v3", "zadig-3.0.exe"), release("v3", "../zadig-3.0.exe", "zadig-3.0.exe.txt", None),
        {"tag_name": "v3", "assets": None}, {"tag_name": "v3", "assets": [None]},
    ]
    assert zadig.find_newest(odd) is None and zadig.find_newest([]) is None


def test_downloads_and_replaces(github):
    assert zadig.saved() is None and zadig.check() == "2.9"
    keep("zadig-2.8.exe")
    keep("other.exe")
    assert zadig.saved() == "2.8" and zadig.check() == "2.9"
    zadig.download()
    assert names() == ["other.exe", "zadig-2.9.exe"] and zadig.saved() == "2.9" and zadig.check() is None
    assert github["asked"][-2] == "/download/v1.5.1/zadig-2.9.exe"
    assert github["asked"][0] == "/repos/pbatard/libwdi/releases?per_page=100"


def test_keeps_the_old_one_if_the_new_one_is_not_signed(github):
    keep("zadig-2.8.exe")
    github["file"] = b"other"
    with pytest.raises(zadig.ZadigError, match="signature"):
        zadig.download()
    assert names() == ["zadig-2.8.exe"]
    assert sorted(os.listdir(os.path.dirname(zadig.folder()))) == ["zadig"]


def test_opens_the_saved_one_without_github(github):
    github["status"] = 500
    keep("zadig-2.9.exe")
    assert zadig.check() is None
    zadig.open_saved()
    assert github["opened"] == [(os.path.join(zadig.folder(), "zadig-2.9.exe"), zadig.folder())]
    with open(os.path.join(zadig.folder(), "zadig.ini")) as f:
        assert "list_all = true" in f.read()
    with pytest.raises(releases.ReleaseError):
        zadig.download()


def test_checks_again_before_opening(github):
    with pytest.raises(zadig.ZadigError, match="download"):
        zadig.open_saved()
    keep("zadig-2.9.exe", b"changed")
    with pytest.raises(zadig.ZadigError, match="signature"):
        zadig.open_saved()
    assert github["opened"] == []


def test_says_when_windows_was_not_allowed(github, monkeypatch):
    def refuse(path, cwd):
        error = OSError("cancelled")
        error.winerror = zadig.REFUSED
        raise error

    monkeypatch.setattr(os, "startfile", refuse, raising=False)
    keep("zadig-2.9.exe")
    with pytest.raises(zadig.ZadigError, match="not allowed"):
        zadig.open_saved()


def test_limits_the_size(github, monkeypatch):
    monkeypatch.setattr(zadig, "MAX_FILE", 3)
    with pytest.raises(zadig.ZadigError, match="too large"):
        zadig.download()
    assert names() == []


def test_page(client, github):
    ask = lambda path, method="POST": json.loads(client(path, method)[1])  # noqa: E731
    assert ask("/api/zadig", "GET") == {"saved": None}
    assert ask("/api/zadig/check") == {"newer": "2.9"}
    assert ask("/api/zadig/download") == {"saved": "2.9"}
    assert client("/api/zadig/open", "POST")[0] == 200 and len(github["opened"]) == 1
    assert ask("/api/storage", "GET")["zadig"] == len(github["file"])
    assert ask("/api/storage/clear/zadig")["zadig"] == 0 and names() == []
    assert client("/api/zadig/open", "POST")[0] == 502


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows itself")
def test_signature_on_windows():
    """Downloads the real one, so a change of its signer or its releases is noticed."""
    zadig.download()
    assert zadig.saved()
    path = zadig.files()[0]
    zadig.check_signature(path)
    assert log.entries(0)[-1]["text"].endswith(f"Valid, {zadig.SIGNER}")
    with open(path, "r+b") as f:
        f.seek(5000)
        f.write(b"changed")
    for other in (path, __file__, os.path.join(os.environ["SystemRoot"], "explorer.exe")):
        with pytest.raises(zadig.ZadigError, match="signature"):
            zadig.check_signature(other)
