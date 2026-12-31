import collections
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


class Reply(io.BytesIO):
    def __init__(self, data, start=0, size=None):
        super().__init__(data)
        self.status = 206 if start else 200
        self.headers = {"Content-Range": f"bytes {start}-{size - 1}/{size}"} if start else {}


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(firmware, "RETRY_WAITS", (0, 0))
    replies = {firmware.CONFIG_PATH: config(), firmware.MODULE_PATH: MODULE}
    requests = []

    @contextlib.contextmanager
    def fake_open(path, query, headers=None):
        requests.append((path, dict(query)))
        reply = replies[path]
        yield reply(headers) if callable(reply) else Reply(reply)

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


def test_versions_are_saved_by_product(server, tmp_path):
    folder = firmware.version_folder(str(tmp_path), "zv902", "01.00.1600")
    assert folder == str(tmp_path / "zv902" / "zv902-01.00.1600")
    old = tmp_path / "zv902-01.00.1600"
    # An old folder without firmware does not count.
    old.mkdir()
    firmware.download("zv902", "01.00.1600", "KEY", folder)
    other = tmp_path / "zv902" / "zv902-01.00.1500"
    other.mkdir()
    (other / "zv902_2805.sig.part").write_bytes(b"IM*H")
    assert firmware.find_downloads(str(tmp_path), "zv902") == {"01.00.1600": True, "01.00.1500": False}
    assert firmware.find_downloads(str(tmp_path), "zv300") == {}
    assert set(firmware.find_files(str(tmp_path))) == {folder, str(other)}
    firmware.remove(folder)
    assert other.exists()
    firmware.remove(str(other))
    assert [path.name for path in tmp_path.iterdir()] == [old.name]


def test_versions_in_old_folders_stay_there(server, tmp_path):
    old = tmp_path / "zv902-01.00.1600"
    firmware.download("zv902", "01.00.1600", "KEY", str(old))
    assert firmware.version_folder(str(tmp_path), "zv902", "01.00.1600") == str(old)
    # Others of the same product are saved in its folder.
    new = firmware.version_folder(str(tmp_path), "zv902", "01.00.1700")
    assert new == str(tmp_path / "zv902" / "zv902-01.00.1700")
    server[0][firmware.CONFIG_PATH] = config("01.00.1700")
    firmware.download("zv902", "01.00.1700", "KEY", new)
    assert firmware.find_downloads(str(tmp_path), "zv902") == {"01.00.1600": True, "01.00.1700": True}
    assert set(firmware.find_files(str(tmp_path))) == {str(old), new}
    firmware.remove(str(old))
    assert firmware.version_folder(str(tmp_path), "zv902", "01.00.1600") == new.replace("1700", "1600")


def test_remove_does_not_follow_links(server, tmp_path):
    folder = tmp_path / "elsewhere"
    firmware.download("zv902", "01.00.1600", "KEY", str(folder))
    link = tmp_path / "zv902-01.00.1600"
    link.symlink_to(folder)
    firmware.remove(str(link))
    assert len(list(folder.iterdir())) == 2


@pytest.mark.parametrize("data", [MODULE + b"x", MODULE[:-1] + b"x", b'{"code": 1}'])
def test_drops_bad_modules(server, tmp_path, data):
    server[0][firmware.MODULE_PATH] = data
    with pytest.raises(FirmwareError):
        firmware.download("zv902", "01.00.1600", "KEY", str(tmp_path))
    assert [p.name for p in tmp_path.iterdir()] == ["zv902.cfg.sig"]


def drop_after(size, data=MODULE, ranges=True):
    """A server that loses the connection after so many bytes. Returns its answer and the ranges it was asked for."""
    asked = []

    def answer(headers):
        start = int((headers or {}).get("Range", "bytes=0-")[6:-1])
        asked.append(start)
        if not ranges:
            start = 0
        return Reply(data[start:start + size], start, len(data))

    return answer, asked


def download(tmp_path, **options):
    seen = []
    firmware.download("zv902", "01.00.1600", "KEY", str(tmp_path), lambda *p: seen.append(p), **options)
    assert seen[-1] == (len(MODULE), len(MODULE))
    return seen


def test_goes_on_after_a_lost_connection(server, tmp_path):
    server[0][firmware.MODULE_PATH], asked = drop_after(200)
    download(tmp_path)
    assert asked == [0, 200, 400, 600]
    assert (tmp_path / "zv902_2805.sig").read_bytes() == MODULE


def test_goes_on_the_next_time(server, tmp_path):
    part = tmp_path / "zv902_2805.sig.part"

    def refuse(headers):
        raise firmware.ConnectionLost("gone")

    part.write_bytes(MODULE[:100])
    server[0][firmware.MODULE_PATH] = refuse
    with pytest.raises(FirmwareError, match="gone"):
        download(tmp_path)
    assert part.read_bytes() == MODULE[:100]
    server[0][firmware.MODULE_PATH], asked = drop_after(1000)
    assert download(tmp_path)[0] == (100, len(MODULE))
    assert asked == [100] and not part.exists()


def test_a_whole_part_is_only_checked(server, tmp_path):
    (tmp_path / "zv902_2805.sig.part").write_bytes(MODULE)
    server[0][firmware.MODULE_PATH], asked = drop_after(1000)
    download(tmp_path)
    assert asked == [] and (tmp_path / "zv902_2805.sig").read_bytes() == MODULE


@pytest.mark.parametrize("part", [b"IM*H" + b"other" * 10, MODULE + b"x"])
def test_starts_over_after_a_damaged_part(server, tmp_path, part):
    (tmp_path / "zv902_2805.sig.part").write_bytes(part)
    server[0][firmware.MODULE_PATH], asked = drop_after(1000)
    download(tmp_path)
    assert asked[-1] == 0 and (tmp_path / "zv902_2805.sig").read_bytes() == MODULE


def test_starts_over_without_ranges(server, tmp_path):
    (tmp_path / "zv902_2805.sig.part").write_bytes(MODULE[:100])
    server[0][firmware.MODULE_PATH], asked = drop_after(1000, ranges=False)
    seen = download(tmp_path)
    assert asked == [100] and (0, len(MODULE)) in seen
    assert (tmp_path / "zv902_2805.sig").read_bytes() == MODULE


def test_an_error_message_does_not_cost_the_part(server, tmp_path):
    part = tmp_path / "zv902_2805.sig.part"
    part.write_bytes(MODULE[:100])
    server[0][firmware.MODULE_PATH] = b'{"code": 1}'
    with pytest.raises(FirmwareError, match="did not send"):
        download(tmp_path)
    assert part.read_bytes() == MODULE[:100]


def test_no_part_stays_next_to_a_whole_file(server, tmp_path):
    download(tmp_path)
    server[0][firmware.MODULE_PATH] = MODULE[:-1]
    with pytest.raises(FirmwareError, match="incomplete"):
        download(tmp_path, again=True)
    assert sorted(path.name for path in tmp_path.iterdir()) == ["zv902.cfg.sig", "zv902_2805.sig"]


def test_cancel_while_waiting_for_the_connection(server, tmp_path, monkeypatch):
    monkeypatch.setattr(firmware, "RETRY_WAITS", (60,))
    server[0][firmware.MODULE_PATH] = MODULE[:100]
    calls = []

    def progress(done, total):
        calls.append(done)
        if calls.count(100) > 1:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        firmware.download("zv902", "01.00.1600", "KEY", str(tmp_path), progress)
    assert (tmp_path / "zv902_2805.sig.part").read_bytes() == MODULE[:100]


def test_space_is_shared(server, tmp_path, monkeypatch):
    usage = collections.namedtuple("usage", "free")
    monkeypatch.setattr(firmware.shutil, "disk_usage", lambda folder: usage(len(MODULE) + 10))
    errors = []

    def progress(done, total):
        # The first call comes before anything has arrived.
        if not errors:
            errors.append(None)
            with pytest.raises(FirmwareError, match="besides the other downloads") as error:
                firmware.download("zv902", "01.00.1600", "KEY", str(tmp_path / "second"))
            errors.append(error)

    firmware.download("zv902", "01.00.1600", "KEY", str(tmp_path / "first"), progress)
    assert len(errors) == 2
    firmware.download("zv902", "01.00.1600", "KEY", str(tmp_path / "second"))
    assert not firmware._claims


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


def make_version(version="01.00.1600", file="zv902_2805.sig", data=MODULE):
    raw = config(version, file, data).replace(b"<device>", b'<device id="zv902">')
    # The size of the header's payload grows with the product.
    raw = bytearray(raw)
    struct.pack_into("<5I", raw, 8, len(raw), 0, 0xE0, 0, len(raw) - 0xE0)
    return [("zv902.cfg.sig", bytes(raw)), (file, data)]


def import_files(parent, files, sizes=None):
    listed = sizes or [(name, len(data)) for name, data in files]
    body = io.BytesIO(b"".join(data for _, data in files))
    claim = lambda product, version: contextlib.nullcontext()
    return firmware.import_version(str(parent), listed, body.read, ["zv902"], claim)


def test_import(tmp_path):
    files = [*make_version(), ("notes.sig", b"other")]
    # Browsers may rename a config when it is saved twice.
    files[0] = ("zv902 (1).cfg.sig", files[0][1])
    assert import_files(tmp_path, files) == ("zv902", "01.00.1600")
    folder = tmp_path / "zv902" / "zv902-01.00.1600"
    assert sorted(path.name for path in folder.iterdir()) == ["zv902.cfg.sig", "zv902_2805.sig"]
    assert firmware.is_verified(str(folder), "zv902", "01.00.1600")
    assert list(tmp_path.iterdir()) == [folder.parent]


@pytest.mark.parametrize("change, message", [
    (lambda files: [], "all files"),
    (lambda files: files[1:], "all files"),
    (lambda files: [files[0], files[0], files[1]], "all files"),
    (lambda files: files[:1], "also needs zv902_2805.sig"),
    (lambda files: [files[0], (files[1][0], MODULE[:-1])], "incomplete"),
    (lambda files: [files[0], (files[1][0], MODULE[:-1] + b"x")], "damaged"),
    (lambda files: [("a.cfg.sig", b"nonsense"), files[1]], "signed config"),
    (lambda files: [("a.cfg.sig", files[0][1].replace(b"zv902", b"wm169", 1)), files[1]], "not supported"),
    (lambda files: [("a.cfg.sig", bytes(firmware.MAX_REPLY + 1)), files[1]], "too large"),
])
def test_bad_imports_change_nothing(tmp_path, change, message):
    import_files(tmp_path, make_version())
    before = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    with pytest.raises(FirmwareError, match=message):
        import_files(tmp_path, change(make_version()))
    assert {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()} == before
    assert len(list(tmp_path.iterdir())) == 1


def test_import_that_stops_early(tmp_path):
    files = make_version()
    sizes = [(name, len(data)) for name, data in files]
    with pytest.raises(FirmwareError, match="did not arrive whole"):
        import_files(tmp_path, [files[0], (files[1][0], MODULE[:50])], sizes)
    assert list(tmp_path.iterdir()) == []
