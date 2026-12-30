import contextlib
import hashlib
import io
import json
import struct

import pytest

from openfpvassistant import firmware
from openfpvassistant.firmware import FirmwareError

MODULE = b"IM*H" + b"module" * 100


def config(version="01.00.1600", file="zv902_2805.sig", data=MODULE, content="aa"):
    md5 = hashlib.md5(data).hexdigest()
    payload = (
        f'<dji><device><firmware><release version="{version}">'
        f'<module id="2805" version="1.2" size="{len(data)}" md5="{md5}" md5_unsign="{content}">{file}</module>'
        "</release></firmware></device></dji>"
    ).encode()
    header = bytearray(0xE0)
    header[:4] = b"IM*H"
    struct.pack_into("<5I", header, 8, 0xE0 + len(payload), 0, 0xE0, 0, len(payload))
    return bytes(header) + payload


@pytest.fixture
def server(monkeypatch):
    replies = {firmware.CONFIG_PATH: config(), firmware.MODULE_PATH: MODULE}
    requests = []

    @contextlib.contextmanager
    def fake_open(path, query, headers=None):
        requests.append((path, dict(query)))
        yield io.BytesIO(replies[path])

    monkeypatch.setattr(firmware, "_open", fake_open)
    return replies, requests


def test_releases_newest_first():
    raw = json.dumps([{"product_version": v} for v in ("01.00.0900", "01.00.1700", "01.00.1600")])
    assert [r.version for r in firmware.parse_releases(raw)] == ["01.00.1700", "01.00.1600", "01.00.0900"]


@pytest.mark.parametrize("raw", [b"<html>", b'{"code": 1}', b"[{}]"])
def test_refuses_bad_lists(raw):
    with pytest.raises(FirmwareError):
        firmware.parse_releases(raw)


def test_download_and_signatures(server, tmp_path):
    seen = []
    firmware.download("zv902", "01.00.1600", "KEY", str(tmp_path), lambda *p: seen.append(p))
    assert (tmp_path / "zv902_2805.sig").read_bytes() == MODULE
    assert (tmp_path / "zv902.cfg.sig").read_bytes() == config()
    assert seen[0] == (0, len(MODULE)) and seen[-1] == (len(MODULE), len(MODULE))
    signatures = [query["signature"] for _, query in server[1]]
    expected = ["KEYzv90201.00.1600", "KEYzv90201.00.160028051.2"]
    assert signatures == [hashlib.md5(text.encode()).hexdigest() for text in expected]


def test_does_not_download_again(server, tmp_path):
    for _ in range(2):
        firmware.download("zv902", "01.00.1600", "KEY", str(tmp_path))
    assert [path for path, _ in server[1]].count(firmware.MODULE_PATH) == 1


def test_download_again_replaces_checked_files(server, tmp_path):
    replies, requests = server
    firmware.download("zv902", "01.00.1600", "KEY", str(tmp_path))
    firmware.download("zv902", "01.00.1600", "KEY", str(tmp_path), again=True)
    assert [path for path, _ in requests].count(firmware.MODULE_PATH) == 2
    # A bad reply does not cost the good file.
    replies[firmware.MODULE_PATH] = MODULE[:-1]
    with pytest.raises(FirmwareError):
        firmware.download("zv902", "01.00.1600", "KEY", str(tmp_path), again=True)
    assert (tmp_path / "zv902_2805.sig").read_bytes() == MODULE


def test_finds_and_removes_downloads(server, tmp_path):
    assert firmware.find_downloads(str(tmp_path / "missing"), "zv902") == {}
    folder = tmp_path / "zv902-01.00.1600"
    firmware.download("zv902", "01.00.1600", "KEY", str(folder))
    partial = tmp_path / "zv902-01.00.1500"
    partial.mkdir()
    (partial / "zv902_2805.sig.part").write_bytes(b"IM*H")
    for other in ("zv902-notes", "zv300-01.00.1500", "zv902-01.00.1400"):
        (tmp_path / other).mkdir()
    assert firmware.find_downloads(str(tmp_path), "zv902") == {"01.00.1600": True, "01.00.1500": False}

    (folder / "zv902_2805.sig").write_bytes(MODULE[:-1])
    assert firmware.find_downloads(str(tmp_path), "zv902")["01.00.1600"] is False
    (folder / "mine.txt").write_text("keep")
    firmware.remove(str(folder))
    firmware.remove(str(partial))
    assert [path.name for path in folder.iterdir()] == ["mine.txt"] and not partial.exists()
    assert firmware.find_downloads(str(tmp_path), "zv902") == {}


def test_remove_does_not_follow_links(server, tmp_path):
    folder = tmp_path / "elsewhere"
    firmware.download("zv902", "01.00.1600", "KEY", str(folder))
    link = tmp_path / "zv902-01.00.1600"
    link.symlink_to(folder)
    firmware.remove(str(link))
    assert len(list(folder.iterdir())) == 2


@pytest.mark.parametrize("data", [MODULE[:-1], MODULE + b"x", MODULE[:-1] + b"x", b'{"code": 1}'])
def test_drops_bad_modules(server, tmp_path, data):
    server[0][firmware.MODULE_PATH] = data
    with pytest.raises(FirmwareError):
        firmware.download("zv902", "01.00.1600", "KEY", str(tmp_path))
    assert [p.name for p in tmp_path.iterdir()] == ["zv902.cfg.sig"]


@pytest.mark.parametrize("file", ["../evil.sig", "/tmp/evil.sig", "a/b.sig", ".sig", "evil.sh"])
def test_refuses_unsafe_names(file):
    with pytest.raises(FirmwareError):
        firmware.parse_config(config(file=file))


def test_refuses_other_version(server, tmp_path):
    with pytest.raises(FirmwareError, match="got 01.00.1600"):
        firmware.download("zv902", "01.00.1700", "KEY", str(tmp_path))


def test_compare():
    old, new = (firmware.parse_config(config(content=c)) for c in ("aa", "bb"))
    assert firmware.compare(old, new) == [("2805", "changed")]
    assert firmware.compare(old, old) == [("2805", "same")]
