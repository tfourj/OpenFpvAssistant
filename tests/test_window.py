import sys
import threading
from types import SimpleNamespace

import pytest

from openfpvassistant import cli, window
from openfpvassistant.server import App, make_server


class Event(list):
    def __iadd__(self, handler):
        self.append(handler)
        return self


class Error(Exception):
    pass


def library(start):
    events = SimpleNamespace(closing=Event())
    return SimpleNamespace(
        create_window=lambda *args, **options: SimpleNamespace(events=events),
        start=lambda icon, gui: start(events), errors=SimpleNamespace(WebViewException=Error),
    )


def test_window_stays_open_while_busy(monkeypatch, tmp_path):
    app = App(tmp_path, demo=True)
    server, url = make_server(app)
    seen = []

    def start(events):
        close = events.closing[0]
        seen.append(close())
        app._activation = {"state": "running"}
        seen.append(close())

    monkeypatch.setitem(sys.modules, "webview", library(start))
    window.show(server, url, app.busy)
    server.server_close()
    assert seen == [True, False]
    assert not [t for t in threading.enumerate() if "serve_forever" in t.name]


def test_browser_is_used_without_a_window(monkeypatch, tmp_path, capsys):
    def start(events):
        raise Error("no web view")

    opened = []

    def stop(url):
        opened.append(url)
        raise KeyboardInterrupt

    monkeypatch.setitem(sys.modules, "webview", library(start))
    monkeypatch.setattr(cli.webbrowser, "open", stop)
    assert cli.main(["app", "--demo", "--folder", str(tmp_path)]) == 0
    assert len(opened) == 1
    assert "using the browser instead" in capsys.readouterr().err


@pytest.mark.parametrize("option", ["--browser", "--no-browser"])
def test_no_window_when_not_wanted(monkeypatch, tmp_path, option):
    monkeypatch.setattr(window, "show", lambda *args: pytest.fail("a window was opened"))
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: None)
    server = SimpleNamespace(serve_forever=lambda: None, server_close=lambda: None)
    monkeypatch.setattr(cli, "make_server", lambda app, port: (server, "http://127.0.0.1/"))
    assert cli.main(["app", "--demo", option, "--folder", str(tmp_path)]) == 0


def test_only_the_own_page_may_copy_in_qt(monkeypatch):
    class Page:
        Feature = SimpleNamespace(ClipboardReadWrite="copy")
        PermissionPolicy = SimpleNamespace(PermissionGrantedByUser="granted", PermissionDeniedByUser="denied")

    view = SimpleNamespace(WebPage=type("WebPage", (), {}))
    qt = SimpleNamespace(is_webengine=True, QWebPage=Page, BrowserView=view)
    monkeypatch.setitem(sys.modules, "webview", SimpleNamespace())
    monkeypatch.setitem(sys.modules, "webview.platforms", SimpleNamespace(qt=qt))
    assert window._use_qt("http://127.0.0.1:81/#token")
    answers = []
    page = view.WebPage()
    page.setFeaturePermission = lambda origin, feature, policy: answers.append(policy)
    own, other = (SimpleNamespace(host=lambda: "127.0.0.1", port=lambda port=port: port) for port in (81, 82))
    for origin, feature in ((own, "copy"), (other, "copy"), (own, "camera")):
        page.onFeaturePermissionRequested(origin, feature)
    assert answers == ["granted", "denied", "denied"]
