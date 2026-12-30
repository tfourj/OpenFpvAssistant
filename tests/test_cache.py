import threading
import time

import pytest

from openfpvassistant import cache, firmware, simulator
from openfpvassistant.cache import LIST_AGE, Cache
from openfpvassistant.firmware import FirmwareError

LIST = [firmware.Release("01.00.0900", "2026-04-08", "notes"), firmware.Release("01.00.0400", "", "")]


@pytest.fixture
def asked(monkeypatch):
    """What DJI was asked for."""
    asked = []

    def releases(product, value):
        asked.append("list")
        time.sleep(0.02)
        return LIST

    def config(product, version, value):
        asked.append(version)
        raw = simulator.make_config(product, version)
        return raw, firmware.parse_config(raw)

    monkeypatch.setattr(firmware, "fetch_releases", releases)
    monkeypatch.setattr(firmware, "fetch_config", config)
    return asked


def test_asks_once_and_remembers_after_a_restart(tmp_path, asked):
    first = Cache(tmp_path)
    threads = [threading.Thread(target=first.releases, args=("zv300", "KEY")) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    for known in (first, Cache(tmp_path)):
        releases, checked = known.releases("zv300", "KEY")
        assert releases == LIST and 0 <= time.time() - checked < 60
        assert known.config("zv300", "01.00.0900", "KEY").version == "01.00.0900"
    assert asked == ["list", "01.00.0900"]
    first.releases("zv902", "KEY")
    assert asked[2:] == ["list"]


@pytest.mark.parametrize("passed, count", [(LIST_AGE - 60, 1), (LIST_AGE + 60, 2), (-3600, 2)])
def test_old_lists_are_read_again(tmp_path, asked, monkeypatch, passed, count):
    known = Cache(tmp_path)
    known.releases("zv300", "KEY")
    now = time.time()
    monkeypatch.setattr(cache.time, "time", lambda: now + passed)
    known.releases("zv300", "KEY")
    assert asked == ["list"] * count


def test_check_again_reads_the_list_and_configs(tmp_path, asked):
    known = Cache(tmp_path)
    for again in (False, True):
        known.releases("zv300", "KEY", again)
        known.config("zv300", "01.00.0900", "KEY")
    assert asked == ["list", "01.00.0900"] * 2


def test_failed_check_keeps_what_is_known(tmp_path, asked, monkeypatch):
    known = Cache(tmp_path)
    known.releases("zv300", "KEY")
    known.config("zv300", "01.00.0900", "KEY")

    def fail(*args):
        raise FirmwareError("cannot reach DJI's server")

    monkeypatch.setattr(firmware, "fetch_releases", fail)
    with pytest.raises(FirmwareError):
        known.releases("zv300", "KEY", again=True)
    assert known.releases("zv300", "KEY")[0] == LIST
    assert known.config("zv300", "01.00.0900", "KEY") and asked == ["list", "01.00.0900"]


@pytest.mark.parametrize("data", [b"", b"[]", b"{}", b'{"checked": "x", "releases": []}', b"\xff",
                                  simulator.make_config("zv300", "01.00.0400")])
def test_damaged_files_are_read_again(tmp_path, asked, data):
    known = Cache(tmp_path)
    known.releases("zv300", "KEY")
    known.config("zv300", "01.00.0900", "KEY")
    for path in (tmp_path / "zv300").iterdir():
        path.write_bytes(data)
    assert known.releases("zv300", "KEY")[0] == LIST
    assert known.config("zv300", "01.00.0900", "KEY").version == "01.00.0900"
    assert asked == ["list", "01.00.0900"] * 2


def test_works_without_a_folder_or_space(tmp_path, asked):
    (tmp_path / "file").write_bytes(b"")
    for known in (Cache(), Cache(tmp_path / "file")):
        assert known.releases("zv300", "KEY", again=True)[0] == LIST
        assert known.config("zv300", "01.00.0900", "KEY").version == "01.00.0900"


def test_names_cannot_leave_the_folder(tmp_path, asked):
    known = Cache(tmp_path)
    with pytest.raises(FirmwareError):
        known.releases("../x", "KEY")
    with pytest.raises(FirmwareError):
        known.config("zv300", "../../x", "KEY")
    assert asked == []
