import http.client
import json
import os
import threading
import time
from urllib.parse import quote

import pytest

from openfpvassistant import account, connected, firmware, known, login, server, signing, simulator, update
from openfpvassistant.device import DeviceError, DeviceInfo
from openfpvassistant.server import App


def test_page_and_device(client):
    assert client("/")[0] == 200
    status, body = client("/api/device")
    assert status == 200 and json.loads(body)["device"]["product"] == "zv300"
    assert json.loads(body)["device"]["release"] == "01.00.0900"
    assert json.loads(body)["device"]["rollback"] == 0


@pytest.mark.parametrize("headers", [{"X-Token": ""}, {"X-Token": "wrong"}, {"Host": "evil.example"}])
def test_other_sites_are_refused(client, headers):
    assert client("/api/device", **headers)[0] == 403
    assert client("/api/firmware/zv902/download/01.00.1600", "POST", **headers)[0] == 403


def test_logs(client, monkeypatch):
    client("/api/device")
    client("/api/account/sign-in", "POST", VALUES)
    client("/api/downloads")
    monkeypatch.setattr(client.app, "sign_out", lambda: {}["private"])
    assert client("/api/account/sign-out", "POST")[0] == 500
    entries = json.loads(client("/api/logs/0")[1])["entries"]
    shown = "\n".join(entry["text"] for entry in entries)
    assert "GET /api/device" in shown and "POST /api/account/sign-in" in shown and "KeyError" in shown
    assert not any(value in shown for value in ("hunter2", "a@example.com", "/api/downloads", "/api/logs", "DEMO0000"))
    assert json.loads(client(f"/api/logs/{entries[-1]['id']}")[1]) == {"entries": [], "file": None}
    assert client("/api/logs/0", **{"X-Token": "wrong"})[0] == 403
    assert client("/api/logs/clear", "POST")[0] == 200
    assert json.loads(client("/api/logs/0")[1]) == {"entries": [], "file": None}


def test_download_needs_post(client):
    assert client("/api/firmware/zv902/download/01.00.1600")[0] == 404


def follow_downloads(client):
    for _ in range(500):
        jobs = json.loads(client("/api/downloads")[1])["downloads"]
        if not any(job["state"] in server.ACTIVE for job in jobs):
            return jobs
        time.sleep(0.01)
    raise AssertionError(f"still {jobs}")


def save_version(client, version="01.00.1500"):
    folder = firmware.version_folder(client.app.folder, "zv300", version)
    os.makedirs(folder)
    simulator.write_version(folder, "zv300", version=version)
    return folder


def test_saved_firmware_is_shown_and_removed(client, monkeypatch):
    opened = []
    monkeypatch.setattr(server.subprocess, "Popen", lambda command, **options: opened.append(command))
    monkeypatch.setattr(server.sys, "platform", "darwin")
    assert client("/api/firmware/zv300/show/01.00.1500", "POST")[0] == 502
    folder = save_version(client)
    reply = json.loads(client("/api/firmware/zv300/downloads")[1])
    assert list(reply["versions"]) == ["01.00.1500"] and reply["show"] == "Show in Finder"
    assert client("/api/firmware/zv300/show/01.00.1500", "POST")[0] == 200
    assert opened == [["open", folder]]

    job = {"product": "zv300", "version": "01.00.1500", "folder": folder, "state": "running"}
    client.app._queue = [job]
    assert client("/api/firmware/zv300/remove/01.00.1500", "POST")[0] == 502 and os.path.isdir(folder)
    job["state"] = "done"
    assert json.loads(client("/api/firmware/zv300/remove/01.00.1500", "POST")[1])["versions"] == {}
    assert not os.path.exists(folder) and client.app.queue() == {"downloads": []}


def test_levels_of_saved_firmware(client):
    for version, level in (("01.00.1000", 0), ("01.00.1500", 2), ("01.00.1600", 1)):
        simulator.write_version(save_version(client, version), "zv300", rollback=level, version=version)
    with open(os.path.join(client.app.folder, "zv300", "zv300-01.00.1600", "zv300.cfg.sig"), "wb") as f:
        f.write(b"damaged")
    reply = json.loads(client("/api/firmware/zv300/downloads")[1])
    assert reply["levels"] == {"01.00.1000": 0, "01.00.1500": 2} and reply["versions"]["01.00.1600"] is False


def test_saved_firmware_needs_the_token_and_post(client):
    folder = save_version(client)
    for action in ("show", "remove", "download-again"):
        path = f"/api/firmware/zv300/{action}/01.00.1500"
        assert client(path, "POST", **{"X-Token": "wrong"})[0] == 403 and client(path)[0] == 404
    assert client("/api/firmware/zv300/remove/..", "POST")[0] == 502 and os.path.isdir(folder)


def read_version(tmp_path, version="01.00.0700"):
    """Return a version as another computer has it, the config first."""
    folder = tmp_path / "copy"
    folder.mkdir()
    simulator.write_version(folder, "zv300", version=version)
    return sorted(((path.name, path.read_bytes()) for path in folder.iterdir()), key=lambda f: ".cfg." not in f[0])


def send_files(client, files, **headers):
    listed = quote(json.dumps([[name, len(data)] for name, data in files]))
    body = b"".join(data for _, data in files)
    return client("/api/firmware-import", "POST", body, **({"X-Files": listed} | headers))


def test_import(client, tmp_path):
    files = read_version(tmp_path)
    status, body = send_files(client, files)
    assert (status, json.loads(body)) == (200, {"product": "zv300", "version": "01.00.0700"})
    assert json.loads(client("/api/firmware/zv300/downloads")[1])["versions"] == {"01.00.0700": True}


def test_refused_imports(client, tmp_path):
    files = read_version(tmp_path)
    try:
        assert send_files(client, files, **{"X-Token": "wrong"})[0] == 403
    except (http.client.HTTPException, ConnectionError):
        # The server may close the connection first, as it does not read these files.
        pass
    assert not list(tmp_path.glob("zv300*")) and not list(tmp_path.glob("import-*"))
    for listed in ("", "5", "[[1, 2]]", '[["a.cfg.sig", -1]]', '[["a.cfg.sig"]]'):
        assert send_files(client, files, **{"X-Files": listed})[0] == 502
    client.app._install = {"state": "running"}
    status, body = send_files(client, files)
    assert status == 502 and "wait for" in json.loads(body)["error"]
    assert not list(tmp_path.glob("zv300*")) and not list(tmp_path.glob("import-*"))


def test_download_again(client, monkeypatch):
    calls = []
    monkeypatch.setattr(firmware, "download", lambda *args: calls.append((args[1], args[-1])))
    for action in ("download", "download-again"):
        client(f"/api/firmware/zv300/{action}/01.00.1500", "POST")
        assert [job["state"] for job in follow_downloads(client)] == ["done"]
    assert calls == [("01.00.1500", False), ("01.00.1500", True)]


def test_failed_download_is_reported(client, monkeypatch):
    def fail(*args):
        raise firmware.FirmwareError("no luck")

    monkeypatch.setattr(firmware, "download", fail)
    assert client("/api/firmware/zv902/download/01.00.1600", "POST")[0] == 200
    [job] = follow_downloads(client)
    assert (job["state"], job["error"]) == ("failed", "no luck")
    assert json.loads(client("/api/downloads/clear", "POST")[1]) == {"downloads": []}


def test_downloads_wait_for_each_other(client, monkeypatch):
    reached, go_on = threading.Event(), threading.Event()
    calls = []

    def download(product, version, value, folder, progress, again):
        calls.append(version)
        progress(1, 4)
        reached.set()
        assert go_on.wait(5)
        progress(4, 4)

    monkeypatch.setattr(firmware, "download", download)
    client("/api/settings/downloads/1", "POST")
    for version in ("01.00.0900", "01.00.1000", "01.00.1100", "01.00.1300"):
        assert client(f"/api/firmware/zv300/download/{version}", "POST")[0] == 200
    assert reached.wait(5)
    jobs = json.loads(client("/api/downloads")[1])["downloads"]
    assert [job["state"] for job in jobs] == ["running", "waiting", "waiting", "waiting"]
    assert (jobs[0]["done"], jobs[0]["total"]) == (1, 4)
    # The same version is not added twice, and its files are not removed or installed meanwhile.
    assert client("/api/firmware/zv300/download/01.00.1000", "POST")[0] == 502
    assert client("/api/firmware/zv300/remove/01.00.1000", "POST")[0] == 502
    assert post(client, "start", **CHOSEN)[0] == 502

    assert client(f"/api/downloads/cancel/{jobs[2]['id']}", "POST")[0] == 200
    left = json.loads(client(f"/api/downloads/cancel/{jobs[0]['id']}", "POST")[1])["downloads"]
    assert [job["state"] for job in left] == ["stopping", "waiting", "stopped", "waiting"]
    assert len(json.loads(client("/api/downloads/clear", "POST")[1])["downloads"]) == 3
    go_on.set()
    assert [job["state"] for job in follow_downloads(client)] == ["stopped", "done", "done"]
    assert calls == ["01.00.0900", "01.00.1000", "01.00.1300"]


def test_several_downloads_at_once(client, monkeypatch):
    go_on = {f"01.00.0{number}00": threading.Event() for number in range(1, 6)}

    def download(product, version, value, folder, progress, again):
        assert go_on[version].wait(5)

    def states(expected):
        for _ in range(500):
            found = [job["state"] for job in client.app.queue()["downloads"]]
            if found == expected:
                return
            time.sleep(0.01)
        raise AssertionError(f"still {found}")

    monkeypatch.setattr(firmware, "download", download)
    for version in go_on:
        client(f"/api/firmware/zv300/download/{version}", "POST")
    states(["running", "running", "waiting", "waiting", "waiting"])
    assert json.loads(client("/api/settings/downloads/3", "POST")[1])["downloads"] == 3
    states(["running", "running", "running", "waiting", "waiting"])
    # The running ones go on, and none is added until fewer than the new number are left.
    client("/api/settings/downloads/1", "POST")
    go_on["01.00.0200"].set()
    states(["running", "done", "running", "waiting", "waiting"])
    go_on["01.00.0100"].set()
    states(["done", "done", "running", "waiting", "waiting"])
    go_on["01.00.0300"].set()
    states(["done", "done", "done", "running", "waiting"])
    go_on["01.00.0400"].set(), go_on["01.00.0500"].set()
    states(["done"] * 5)
    assert not client.app._speeds
    for count in ("0", "5", "x"):
        assert client(f"/api/settings/downloads/{count}", "POST")[0] == 404


def test_speed(monkeypatch):
    now = 100.0
    monkeypatch.setattr(server.time, "monotonic", lambda: now)
    speed = server.Speed()
    assert speed.value() is None
    # What was there before does not count.
    speed.add(5000)
    assert speed.value() is None
    for _ in range(10):
        now += 1
        speed.add(5000 + int(now - 100) * 100)
    assert speed.value() == 100
    now += 2
    assert 0 < speed.value() < 100
    now += 10
    assert speed.value() == 0
    speed.add(0)
    assert speed.value() is None


def test_queue_goes_on_after_an_unexpected_error(client, monkeypatch):
    secret = "hunter2"

    def download(product, version, *args):
        if version == "01.00.0900":
            raise KeyError(secret)

    monkeypatch.setattr(firmware, "download", download)
    for version in ("01.00.0900", "01.00.1000"):
        client(f"/api/firmware/zv300/download/{version}", "POST")
    assert [job["state"] for job in follow_downloads(client)] == ["failed", "done"]
    assert secret not in client("/api/logs/0")[1].decode()


def test_queue_needs_the_token_and_post(client):
    for path in ("/api/downloads/clear", "/api/downloads/cancel/x"):
        assert client(path, "POST", **{"X-Token": "wrong"})[0] == 403 and client(path)[0] == 404


VALUES = json.dumps({"account": "a@example.com", "password": "hunter2"})
SIGNED_IN = b'{"source": "app", "available": ["app"], "names": {}}'


def test_sign_in_and_out(client, monkeypatch):
    client.app.demo = False
    saved = {}
    monkeypatch.setattr(account, "sign_in", lambda name, password, *rest: saved.update(id="1", sent=(name, password)))
    monkeypatch.setattr(account, "sign_out", saved.clear)

    def current(service):
        if saved:
            return "private-id", "app"
        raise account.AccountError("not signed in")

    monkeypatch.setattr(account, "current_user_id", current)
    monkeypatch.setattr(account, "available", lambda service: ["app"] if saved else [])
    assert client("/api/account") == (200, b'{"source": null, "available": [], "names": {}}')
    assert client("/api/account/sign-in", "POST", VALUES) == (200, SIGNED_IN)
    assert saved["sent"] == ("a@example.com", "hunter2")
    assert client("/api/account") == (200, SIGNED_IN)
    assert client("/api/account/sign-out", "POST") == (200, b'{"source": null, "available": [], "names": {}}')


def test_refused_sign_in_is_reported(client, monkeypatch):
    client.app.demo = False

    def refuse(*args):
        raise login.LoginError("wrong password")

    monkeypatch.setattr(account, "sign_in", refuse)
    assert client("/api/account/sign-in", "POST", VALUES) == (502, b'{"error": "wrong password"}')


def test_captcha_goes_through_the_page(client, monkeypatch):
    client.app.demo = False
    solved = []

    def sign_in(name, password, service, captcha):
        if captcha is None:
            raise login.CaptchaNeeded("site-key")
        solved.append(captcha)

    monkeypatch.setattr(account, "sign_in", sign_in)
    monkeypatch.setattr(account, "current_user_id", lambda service: ("private-id", "app"))
    monkeypatch.setattr(account, "available", lambda service: ["app"])
    assert client("/api/account/sign-in", "POST", VALUES) == (200, b'{"captcha": "site-key"}')
    values = json.loads(VALUES)
    assert client("/api/account/sign-in", "POST", json.dumps(values | {"captcha": 5}))[0] == 502
    body = json.dumps(values | {"captcha": "s" * 8000})
    assert client("/api/account/sign-in", "POST", body) == (200, SIGNED_IN)
    assert solved == ["s" * 8000]


def test_demo_sign_in_contacts_nobody(client, monkeypatch, account_file):
    monkeypatch.setattr(account, "sign_in", None)
    status, body = client("/api/account/sign-in", "POST", VALUES)
    names = {"app": "a•••@example.com"}
    assert (status, json.loads(body)) == (200, {"source": "app", "available": ["app"], "names": names})
    assert client("/api/account/sign-out", "POST") == (200, b'{"source": null, "available": [], "names": {}}')
    assert not account_file.exists()


@pytest.mark.parametrize("body", [None, "", "[]", "{", '{"account": 1, "password": "x"}', "x" * 20000])
def test_bad_sign_in_requests(client, body):
    assert client("/api/account/sign-in", "POST", body)[0] == 502


def test_other_sites_cannot_sign_in(client):
    assert client("/api/account/sign-in", "POST", VALUES, **{"X-Token": "wrong"})[0] == 403
    assert client("/api/account/sign-in")[0] == 404


def finish_activation(client):
    for _ in range(300):
        state = json.loads(client("/api/activation")[1])
        if state["state"] != "running":
            return state
        time.sleep(0.01)
    raise AssertionError("still running")


def start(client, key):
    status, body = client("/api/activation/start", "POST", json.dumps({"id": key}))
    return status, json.loads(body)


def test_demo_activation(client, monkeypatch):
    monkeypatch.setattr(connected, "find", None)
    monkeypatch.setattr(connected, "activate", None)
    assert client("/api/activation/check", "POST") == (502, b'{"error": "sign in first"}')
    client("/api/account/sign-in", "POST", VALUES)
    found = json.loads(client("/api/activation/check", "POST")[1])
    assert (found["product"], found["serial_end"], found["package"]) == ("zv300", "0000", "01.00.0700")
    assert client("/api/activation")[1] == b'{"state": "idle"}'
    assert start(client, found["id"])[1]["state"] == "running"
    assert finish_activation(client) == {"state": "done"}
    assert json.loads(client("/api/device")[1])["device"]["activated"] is True


@pytest.mark.parametrize("product", ["zv902", "za530", "za5305"])
def test_demo_of_other_devices(client, monkeypatch, product):
    monkeypatch.setattr(client.app, "_demo_device", server.App(client.app.folder, demo=product)._demo_device)
    client("/api/account/sign-in", "POST", VALUES)
    before = json.loads(client("/api/device")[1])
    assert before["device"]["product"] == product and before["activates"] and before["updates"]
    found = json.loads(client("/api/activation/check", "POST")[1])
    assert found["product"] == product and found["tried"]
    start(client, found["id"])
    assert finish_activation(client) == {"state": "done"}
    post(client, "start", product=product, version="01.00.1700", serial="DEMO0000000000")
    post(client, "install", id=follow_update(client, "confirm", "failed")["id"])
    assert follow_update(client, "done", "failed")["state"] == "done"
    after = json.loads(client("/api/device")[1])["device"]
    assert after["activated"] and after["release"] == "01.00.1700"


@pytest.fixture
def real(client, monkeypatch):
    """Not the demo, but with the part that reaches the goggles and DJI replaced."""
    client.app.demo = False
    started = []
    info = DeviceInfo("zv300 gl Ver.A", "zv300", None, "10.00.34.34", False, "SERIAL1234")
    found = connected.Found(info, "00.00.0000", "assistant", "private-id", b"private-key")
    monkeypatch.setattr(connected, "find", lambda service, progress, *port: progress("Reading") or found)
    monkeypatch.setattr(connected, "activate", lambda found, progress: started.append(found))
    return started


def test_activation_starts_once_per_check(client, real):
    status, body = client("/api/activation/check", "POST")
    found = json.loads(body)
    assert status == 200 and found["package"] is None and found["serial_end"] == "1234"
    assert not any(value in body for value in (b"private-id", b"private-key", b"SERIAL"))
    assert client("/api/activation/reading")[1] == b'{"step": "Reading"}'
    assert real == []
    assert start(client, "wrong")[0] == 502 and start(client, None)[0] == 502
    assert start(client, found["id"])[0] == 200
    assert finish_activation(client) == {"state": "done"}
    assert start(client, found["id"])[0] == 502
    assert len(real) == 1


def test_failed_activation_is_reported(client, real, monkeypatch):
    def fail(found, progress):
        raise DeviceError("no luck")

    monkeypatch.setattr(connected, "activate", fail)
    start(client, json.loads(client("/api/activation/check", "POST")[1])["id"])
    assert finish_activation(client) == {"state": "failed", "error": "no luck"}


def test_activation_needs_the_token_and_post(client, real):
    key = json.loads(client("/api/activation/check", "POST")[1])["id"]
    body = json.dumps({"id": key})
    assert client("/api/activation/start", "POST", body, **{"X-Token": "wrong"})[0] == 403
    assert client("/api/activation/start")[0] == 404
    assert real == []


@pytest.mark.parametrize("version, expected", [
    ("10.00.67.17", ["01.00.1600", None, True]), ("10.00.34.34", [None, "01.00.0200", False]),
    ("10.00.60.00", ["01.00.0200", "01.00.1600", False]), ("10.00.70.00", ["01.00.1700", None, False]),
])
def test_installed_release(client, monkeypatch, version, expected):
    monkeypatch.setattr(known, "MODULES", {})
    parts = {"01.00.1700": "10.00.69.07", "01.00.1600": "10.00.67.17", "01.00.0200": "10.00.37.48"}

    def config(product, release, value):
        module = firmware.Module("2805", parts[release], "a.sig", 1, "x", "x")
        return b"", firmware.Config(release, {"2805": module})

    monkeypatch.setattr(firmware, "fetch_releases", lambda *args: [firmware.Release(v, "", "") for v in parts])
    monkeypatch.setattr(firmware, "fetch_config", config)
    status, body = client(f"/api/firmware/zv300/installed/{version}")
    assert status == 200 and list(json.loads(body).values()) == expected
    assert client("/api/firmware/other/installed/1.0")[0] == 502


def test_known_module_is_found_without_dji(client, monkeypatch):
    monkeypatch.setattr(client.app, "_cache", None)
    monkeypatch.setattr(signing, "read_signing_value", None)
    status, body = client("/api/firmware/zv300/installed/10.00.34.34")
    assert (status, json.loads(body)) == (200, {"before": "01.00.0100", "after": None, "exact": True})


def test_unknown_module_only_needs_configs_of_new_versions(client, monkeypatch):
    asked = []

    def config(product, release, value):
        asked.append(release)
        return b"", firmware.Config(release, {"2805": firmware.Module("2805", "10.00.80.00", "a.sig", 1, "x", "x")})

    listed = [firmware.Release(v, "", "") for v in ("01.00.1600", "01.00.1500", "01.00.0200")]
    monkeypatch.setattr(firmware, "fetch_releases", lambda *args: listed)
    monkeypatch.setattr(firmware, "fetch_config", config)
    for version, expected in (("10.00.80.00", ["01.00.1600", None, True]),
                              ("10.00.36.00", ["01.00.0100", "01.00.0200", False])):
        assert list(json.loads(client(f"/api/firmware/zv300/installed/{version}")[1]).values()) == expected
    assert asked == ["01.00.1600"]


def test_list_has_versions_that_dji_removed(client, monkeypatch):
    listed = [firmware.Release("01.00.1600", "2027-01-20", "new"), firmware.Release("01.00.0200", "2024-11-05", "")]
    monkeypatch.setattr(firmware, "fetch_releases", lambda *args: listed)
    releases = json.loads(client("/api/firmware/zv300")[1])["releases"]
    versions = [release["version"] for release in releases]
    assert versions == sorted({"01.00.1600", *known.MODULES["zv300"]}, reverse=True)
    assert releases[0] == {"version": "01.00.1600", "date": "2027-01-20", "notes": "new", "listed": True}
    assert releases[-1] == {"version": "01.00.0100", "date": "", "notes": "", "listed": False}


def test_saved_versions_are_listed_without_dji(client, monkeypatch):
    def refuse(*args):
        raise firmware.FirmwareError("cannot reach DJI's server")

    monkeypatch.setattr(firmware, "fetch_releases", refuse)
    save_version(client, "01.00.0700")
    status, body = client("/api/firmware/zv300")
    reply = json.loads(body)
    assert status == 200 and reply["error"] == "cannot reach DJI's server" and reply["checked"] is None
    versions = [release["version"] for release in reply["releases"]]
    assert versions == sorted({"01.00.0700", *known.MODULES["zv300"]}, reverse=True)
    assert {release["listed"] for release in reply["releases"]} == {None}
    assert client("/api/firmware/zv300/check", "POST")[0] == 502


@pytest.mark.parametrize("modules", known.MODULES.values())
def test_known_modules_rise_with_the_version(modules):
    assert list(modules) == sorted(modules)
    parts = [firmware.version_key(part) for part in modules.values()]
    assert parts == sorted(parts) and len({*modules.values()}) == len(modules)


def test_check_again_asks_for_the_list(client, monkeypatch):
    monkeypatch.setattr(known, "MODULES", {})
    asked = []
    monkeypatch.setattr(client.app._cache, "releases", lambda product, value, again: asked.append(again) or ([], 5))
    assert json.loads(client("/api/firmware/zv300")[1]) == {"releases": [], "checked": 5, "error": None}
    assert client("/api/firmware/zv300/check")[0] == 404
    assert client("/api/firmware/zv300/check", "POST", **{"X-Token": "wrong"})[0] == 403
    assert client("/api/firmware/zv300/check", "POST")[0] == 200 and asked == [False, True]


def test_choosing_an_account_needs_a_new_check(client, real, monkeypatch):
    chosen = []
    monkeypatch.setattr(account, "use", lambda source, service: chosen.append(source))
    monkeypatch.setattr(account, "current_user_id", lambda service: ("private-id", "assistant"))
    monkeypatch.setattr(account, "available", lambda service: ["app", "assistant"])
    monkeypatch.setattr(account, "names", lambda: {"app": "a•••@example.com", "assistant": "b•••@example.com"})
    key = json.loads(client("/api/activation/check", "POST")[1])["id"]
    status, body = client("/api/account/use/assistant", "POST")
    names = {"app": "a•••@example.com", "assistant": "b•••@example.com"}
    assert (status, json.loads(body)) == (
        200, {"source": "assistant", "available": ["app", "assistant"], "names": names},
    )
    assert chosen == ["assistant"] and start(client, key)[0] == 502 and real == []
    assert client("/api/account/use/other", "POST")[0] == 404


def post(client, path, **values):
    status, body = client(f"/api/update/{path}", "POST", json.dumps(values))
    return status, json.loads(body)


def follow_update(client, *states):
    for _ in range(500):
        state = json.loads(client("/api/update")[1])
        if state["state"] in states:
            return state
        time.sleep(0.01)
    raise AssertionError(f"still {state}")


CHOSEN = {"product": "zv300", "version": "01.00.1500", "serial": "DEMO0000000000"}


def test_demo_update(client, monkeypatch):
    monkeypatch.setattr(firmware, "download", None)
    monkeypatch.setattr(connected, "install", None)
    goggles = client.app._demo_device
    assert json.loads(client("/api/device")[1])["updates"] is True
    assert post(client, "start", **CHOSEN)[0] == 200
    waiting = follow_update(client, "confirm", "failed")
    assert waiting["state"] == "confirm" and not goggles.updated and not client.app.busy()
    assert post(client, "start", **CHOSEN)[0] == 502
    assert client("/api/firmware/zv300/download/01.00.1500", "POST")[0] == 502
    assert post(client, "install", id="wrong")[0] == 502 and post(client, "install")[0] == 502
    status, state = post(client, "install", id=waiting["id"])
    assert status == 200 and state["phase"] == "install"
    done = follow_update(client, "done", "failed")
    assert (done["state"], done["started"]) == ("done", True) and goggles.updated
    assert post(client, "install", id=waiting["id"])[0] == 502
    assert post(client, "cancel")[0] == 502


def test_update_is_cancelled_before_installing(client):
    post(client, "start", **CHOSEN)
    follow_update(client, "confirm")
    status, state = post(client, "cancel")
    assert (status, state["state"]) == (200, "running") and "id" not in state
    state = follow_update(client, "failed")
    assert "nothing was installed" in state["error"] and state["started"] is False
    assert not client.app._demo_device.updated


@pytest.fixture
def real_update(client, monkeypatch):
    """Not the demo, but with the download and the goggles replaced."""
    client.app.demo = False
    calls = []

    def download(product, version, value, folder, progress):
        calls.append((product, version))
        os.makedirs(folder)
        simulator.write_version(folder, product)
        progress(1, 1)

    def install(package, serial, progress, confirm):
        calls.append(serial)
        progress("Sending", 50)
        if not confirm(None):
            raise update.UpdateError("stopped, nothing was installed, restart the goggles")
        assert client.app.busy()
        calls.append("installed")

    monkeypatch.setattr(firmware, "download", download)
    monkeypatch.setattr(connected, "install", install)
    return calls


def test_update_downloads_and_installs(client, real_update):
    post(client, "start", **CHOSEN)
    key = follow_update(client, "confirm")["id"]
    assert real_update == [("zv300", "01.00.1500"), "DEMO0000000000"]
    post(client, "install", id=key)
    assert follow_update(client, "done", "failed")["state"] == "done"
    assert real_update[-1] == "installed"


def test_saved_version_is_installed_without_dji(client, real_update):
    save_version(client)
    post(client, "start", **CHOSEN)
    follow_update(client, "confirm")
    assert real_update == ["DEMO0000000000"]
    post(client, "cancel")
    follow_update(client, "failed")


def test_damaged_saved_version_is_downloaded_again(client, real_update, monkeypatch):
    folder = save_version(client)
    [name] = [name for name in os.listdir(folder) if "_1403_" in name]
    with open(os.path.join(folder, name), "r+b") as f:
        f.write(b"x")
    asked = []
    monkeypatch.setattr(firmware, "download", lambda *args: asked.append(args[1]))
    post(client, "start", **CHOSEN)
    assert "does not match" in follow_update(client, "failed")["error"]
    assert asked == ["01.00.1500"] and real_update == []


def test_update_is_cancelled_while_downloading(client, real_update, monkeypatch):
    reached, go_on = threading.Event(), threading.Event()

    def download(product, version, value, folder, progress):
        reached.set()
        go_on.wait(5)
        progress(1, 2)

    monkeypatch.setattr(firmware, "download", download)
    post(client, "start", **CHOSEN)
    assert reached.wait(5) and post(client, "cancel")[0] == 200
    go_on.set()
    assert follow_update(client, "failed")["error"] == "stopped" and real_update == []


@pytest.mark.parametrize("values", [
    {}, CHOSEN | {"serial": ""}, CHOSEN | {"version": "../x"}, CHOSEN | {"product": "wm169"}, CHOSEN | {"serial": 1},
])
def test_bad_updates_are_refused(client, real_update, values):
    assert post(client, "start", **values)[0] == 502
    assert real_update == [] and json.loads(client("/api/update")[1]) == {"state": "idle"}


def test_updates_need_the_token_and_post(client, real_update):
    for path in ("start", "install", "cancel"):
        assert client(f"/api/update/{path}", "POST", json.dumps(CHOSEN), **{"X-Token": "wrong"})[0] == 403
        assert client(f"/api/update/{path}")[0] == 404
    assert real_update == []


PORT = {"name": "usb:1:7", "kind": "usb", "product": 0x1020}


def test_connected_ports(client, monkeypatch):
    def ports():
        return json.loads(client("/api/device/ports")[1])

    assert ports() == {"busy": False, "ports": server.DEMO_PORTS}
    client.app.demo = False
    monkeypatch.setattr(server, "list_connected", lambda: [PORT])
    assert ports() == {"busy": False, "ports": [PORT]}
    with client.app._usb:
        assert ports() == {"busy": True, "ports": []}

    def fail():
        raise server.TransportError("libusb is not available")

    monkeypatch.setattr(server, "list_connected", fail)
    assert ports() == {"busy": False, "ports": []}
    assert not client.app._usb.locked()


def test_chosen_device_is_used_until_it_is_gone(client, monkeypatch):
    other = PORT | {"name": "usb:1:8"}
    plugged, asked = [PORT, other], []

    def use(kind, action, name=None):
        asked.append(name)
        if name == "broken":
            raise DeviceError("no answer")
        return name or "usb:1:7", (DeviceInfo("Board", "zv300", None, None, "SERIAL", True), None, None)

    def find(service, progress, port):
        asked.append(port)
        raise DeviceError("stopped here")

    monkeypatch.setattr(server, "use_connected", use)
    monkeypatch.setattr(server, "list_connected", lambda: plugged)
    monkeypatch.setattr(connected, "find", find)
    client.app.demo = False

    def choose(port):
        status, body = client("/api/device/choose", "POST", json.dumps({"port": port}).encode())
        return json.loads(body)["port"] if status == 200 else status

    assert choose("usb:9:9") == 502 and choose(5) == 502 and asked == []
    assert choose("usb:1:8") == "usb:1:8"
    # An activation has to check the same device.
    assert client("/api/activation/check", "POST")[0] == 502
    client("/api/device")
    assert asked == ["usb:1:8"] * 3
    plugged.remove(other)
    assert client("/api/activation/check", "POST")[0] == 502 and asked[-1] == "usb:1:8"
    client("/api/device")
    assert asked[-1] is None

    plugged.append(PORT | {"name": "broken"})
    assert choose("broken") == 502
    client("/api/device")
    assert asked[-2:] == ["broken", None]

    assert choose("usb:1:7") == "usb:1:7"
    client("/api/settings/choose/off", "POST")
    client("/api/device")
    assert asked[-1] is None
