import gzip
import http.client
import json
import os
import struct
import time
import zlib

import pytest

from openfpvassistant import account, assistant, signing
from openfpvassistant.assistant import AssistantError

APP = "./Applications/DJI Assistant 2(Consumer Drones Series).app/Contents"
SERVICE = (f"{APP}/MacOS/DJIService", b"service" * 1000)
LIBRARY = (f"{APP}/MacOS/DJIServices/{signing.ACTIVATION_LIBRARY}", b"library" * 1000)
OTHER = (f"{APP}/MacOS/other", bytes(300_000))


def make_installer(files=(OTHER, SERVICE, OTHER, LIBRARY), before=b"bom" * 100):
    """Return a made-up installer, laid out like DJI's."""
    payload = b""
    for name, data in [*files, ("TRAILER!!!", b"")]:
        name = name.encode() + b"\0"
        payload += b"070707" + b"0" * 53 + f"{len(name):06o}{len(data):011o}".encode() + name + data
    payload = gzip.compress(payload)
    contents = zlib.compress(
        "<xar><toc><file><name>a.pkg</name><file><name>Payload</name><data>"
        f"<length>{len(payload)}</length><offset>{len(before)}</offset></data></file></file></toc></xar>".encode()
    )
    header = struct.pack(">4sHHQQI", b"xar!", 28, 1, len(contents), 300, 1)
    return header + contents + before + payload


def parts(data, size=1000):
    chunks = iter([data[i:i + size] for i in range(0, len(data), size)])
    return lambda: next(chunks, b"")


@pytest.fixture
def readable(monkeypatch):
    """Accept made-up files."""
    monkeypatch.setattr(assistant, "is_ready", lambda service: os.path.exists(service))


@pytest.mark.parametrize("size", [1, 1000, 10_000_000])
def test_reads_both_files(size):
    files = (SERVICE, LIBRARY) if size == 1 else (OTHER, SERVICE, OTHER, LIBRARY)
    found = assistant.read_installer(parts(make_installer(files), size))
    assert found == {"DJIService": SERVICE[1], signing.ACTIVATION_LIBRARY: LIBRARY[1]}


def test_stops_after_the_files():
    data = make_installer((SERVICE, LIBRARY, (f"{APP}/big", os.urandom(500_000))))
    more, taken = parts(data), []
    assistant.read_installer(lambda: taken.append(more()) or taken[-1])
    assert len(b"".join(taken)) < 20_000


@pytest.mark.parametrize("data, message", [
    (b"", "ends too early"), (b"PK" * 100, "not the macOS installer"), (make_installer()[:-2000], "ends too early"),
    (make_installer((OTHER, SERVICE)), "does not have"),
    (make_installer(before=b"").replace(b"\x1f\x8b", b"\0\0"), "damaged"),
    (struct.pack(">4sHHQQI", b"xar!", 28, 1, 1 << 40, 1, 1), "not the macOS installer"),
    (struct.pack(">4sHHQQI", b"xar!", 28, 1, 40, 1, 1) + bytes(40), "contents"),
])
def test_unusable_installers(data, message):
    with pytest.raises(AssistantError, match=message):
        assistant.read_installer(parts(data))


def test_saves_and_finds_the_files(readable, monkeypatch, tmp_path):
    monkeypatch.setattr(signing, "DEFAULT_SERVICE", str(tmp_path / "installed"))
    monkeypatch.delenv(signing.SERVICE_VARIABLE, raising=False)
    assert assistant.find_service() == str(tmp_path / "installed")
    path = assistant.save({"DJIService": b"a", signing.ACTIVATION_LIBRARY: b"b"})
    assert path == assistant.find_service() and sorted(os.listdir(account.assistant_folder())) == [
        "DJIService", signing.ACTIVATION_LIBRARY,
    ]
    assert assistant.find_service("/given") == "/given"
    (tmp_path / "installed").touch()
    assert assistant.find_service() == str(tmp_path / "installed")


def test_unsupported_files_are_not_kept():
    with pytest.raises(AssistantError, match="not supported"):
        assistant.save({"DJIService": b"a", signing.ACTIVATION_LIBRARY: b"b"})
    assert not os.path.exists(account.assistant_folder())


def follow(client):
    for _ in range(200):
        job = json.loads(client("/api/assistant")[1])
        if job["state"] != "running":
            return job
        time.sleep(0.01)


@pytest.fixture
def without_files(client, tmp_path, readable):
    client.app.service = str(tmp_path / "missing")
    assert json.loads(client("/api/assistant")[1]) == {"state": "idle", "ready": False, "source": "chosen"}
    return client


def test_app_takes_an_installer(without_files):
    client = without_files
    status, body = client("/api/assistant/installer", "POST", b"PK" * 500_000)
    assert status == 200 and "not the macOS installer" in json.loads(body)["error"]
    status, body = client("/api/assistant/installer", "POST", make_installer() + bytes(2_000_000))
    assert (status, json.loads(body)) == (200, {"state": "done", "ready": True, "source": "saved"})
    assert client.app.service == assistant.saved_service()


def test_app_gets_the_files_from_dji(without_files, serve_file):
    address, asked = serve_file(make_installer())
    client = without_files
    assert json.loads(client("/api/assistant/download", "POST")[1])["state"] == "running"
    assert follow(client) == {"state": "done", "ready": True, "source": "saved"}
    assert asked == ["/DJI.pkg"]


def test_download_errors_are_shown(without_files, monkeypatch):
    monkeypatch.setattr(assistant, "INSTALLER", "http://127.0.0.1:9/DJI.pkg")
    without_files("/api/assistant/download", "POST")
    job = follow(without_files)
    assert job["state"] == "failed" and "cannot reach" in job["error"] and not job["ready"]


def test_download_can_be_cancelled(without_files, monkeypatch):
    def endless(progress):
        while True:
            progress(1)
            time.sleep(0.001)

    monkeypatch.setattr(assistant, "download", endless)
    without_files("/api/assistant/download", "POST")
    assert without_files("/api/assistant/download", "POST")[0] == 502
    without_files("/api/assistant/cancel", "POST")
    assert follow(without_files) == {"state": "idle", "ready": False, "source": "chosen"}


def test_other_sites_cannot_send_an_installer(client):
    try:
        assert client("/api/assistant/installer", "POST", make_installer(), **{"X-Token": "wrong"})[0] == 403
    except (http.client.HTTPException, ConnectionError):
        pass
    assert not os.path.exists(account.assistant_folder())
