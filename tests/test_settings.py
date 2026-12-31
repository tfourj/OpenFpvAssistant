import json
import os

import pytest

from openfpvassistant import account, assistant, log, outgoing, releases, server
from openfpvassistant.cache import Cache
from openfpvassistant.settings import Settings

DEFAULTS = {"find": True, "choose": False, "updates": True, "beta": False, "skipped": None, "driver": "auto"}
DEFAULTS |= {"downloads": 2} | outgoing.DEFAULTS


def ask(client, path, method="GET"):
    status, body = client(f"/api/{path}", method)
    return json.loads(body) if status == 200 else status


def put(path, size):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(bytes(size))


def test_choices_are_kept(tmp_path):
    path = str(tmp_path / "saved" / "settings.json")
    Settings(path).set("beta", True)
    assert Settings(path).get() == DEFAULTS | {"beta": True}
    assert Settings().get()["beta"] is False and Settings(beta=True).get()["beta"] is True


@pytest.mark.parametrize("text", [
    "", "[]", '{"updates": "no", "beta": 1, "skipped": true, "driver": [], "other": 1}',
    '{"downloads": 5}', '{"downloads": true}',
])
def test_damaged_settings_are_ignored(text, tmp_path):
    (tmp_path / "settings.json").write_text(text)
    assert Settings(str(tmp_path / "settings.json")).get() == DEFAULTS


def test_options_change_the_check(client, monkeypatch):
    monkeypatch.setattr(releases, "check", lambda beta: "v9.0.0-rc1" if beta else None)
    assert ask(client, "release") == {"version": None}
    assert ask(client, "settings/beta/on", "POST")["beta"] is True
    assert ask(client, "release") == {"version": "v9.0.0-rc1"}
    assert ask(client, "settings/updates/off", "POST")["updates"] is False
    assert ask(client, "release/skip/v9.0.0-rc1", "POST") == ask(client, "settings")
    assert ask(client, "settings")["skipped"] == "v9.0.0-rc1"
    assert ask(client, "settings/skipped/on", "POST") == 404


def test_only_release_pages_are_opened(client, monkeypatch):
    opened = []
    monkeypatch.setattr(server, "_open_outside", opened.append)
    assert ask(client, "release/open/v9.0.0-rc1", "POST") == {}
    assert ask(client, "release/open/v9..", "POST") == 502 and ask(client, "release/skip/vx", "POST") == 502
    assert opened == ["https://github.com/tfourj/OpenFpvAssistant/releases/tag/v9.0.0-rc1"]


def test_storage(client, tmp_path):
    app = client.app
    app._cache = Cache(str(tmp_path / "cache"))
    log.save_to(account.log_file())
    put(os.path.join(app.folder, "zv300-01.00.1500", "a.sig"), 400)
    put(os.path.join(app.folder, "zv300", "zv300-01.00.1600", "a.sig"), 600)
    put(os.path.join(app.folder, "zv300-01.00.1500", "mine.txt"), 5000)
    put(os.path.join(app.folder, "other", "b.sig"), 5000)
    put(str(tmp_path / "cache" / "zv300" / "list.json"), 200)
    put(str(tmp_path / "cache" / "zv300" / "mine.txt"), 5000)
    put(assistant.saved_service(), 30)
    put(f"{account.log_file()}.old", 400)
    storage = ask(client, "storage")
    assert (storage["firmware"], storage["versions"], storage["assistant"], storage["cache"]) == (1000, 2, 30, 200)
    assert storage["logs"] >= 400 and storage["free"] > 0

    assert ask(client, "storage/clear/cache", "POST")["cache"] == 0
    assert os.listdir(tmp_path / "cache" / "zv300") == ["mine.txt"]
    assert ask(client, "storage/clear/logs", "POST")["logs"] < 400
    assert not os.path.exists(f"{account.log_file()}.old")
    assert ask(client, "storage")["firmware"] == 1000 and ask(client, "storage/clear/firmware", "POST") == 404


def test_storage_without_any_folder(client, tmp_path):
    client.app.folder = str(tmp_path / "not" / "there")
    storage = ask(client, "storage")
    assert (storage["firmware"], storage["cache"], storage["logs"]) == (0, 0, 0)


def test_packaged_linux_app_opens_with_the_systems_libraries(monkeypatch):
    started = []
    start = lambda command, **options: started.append((command, options["env"]))  # noqa: E731
    monkeypatch.setattr(server.subprocess, "Popen", start)
    monkeypatch.setattr(server.sys, "platform", "linux")
    monkeypatch.setattr(server.sys, "frozen", True, raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/app")
    server._open_outside("/folder")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/own")
    server._open_outside("/folder")
    assert [(command, env.get("LD_LIBRARY_PATH")) for command, env in started] == [
        (["xdg-open", "/folder"], None), (["xdg-open", "/folder"], "/own"),
    ]
