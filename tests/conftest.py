import http.client
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from openfpvassistant import account, assistant, log, outgoing, signing, windriver
from openfpvassistant.server import App, make_server


@pytest.fixture(autouse=True)
def account_file(tmp_path, monkeypatch):
    """Keep tests away from the real saved account."""
    path = tmp_path / "saved" / "account.json"
    monkeypatch.setattr(account, "account_file", lambda: str(path))
    monkeypatch.setattr(account, "SETTINGS", str(tmp_path / "no-settings"))
    return path


@pytest.fixture(autouse=True)
def empty_log(monkeypatch):
    log.clear()
    monkeypatch.setattr(log, "_hidden", set())
    monkeypatch.setattr(log, "_path", None)


@pytest.fixture(autouse=True)
def automatic_driver(monkeypatch):
    monkeypatch.setattr(windriver, "_chosen", windriver.AUTO)


@pytest.fixture(autouse=True)
def default_requests(monkeypatch):
    monkeypatch.setattr(outgoing, "_chosen", dict(outgoing.DEFAULTS))
    monkeypatch.setattr(account, "_captcha_device_id", None)


@pytest.fixture
def serve():
    servers = []

    def start(answer):
        """Run a server whose answer(body, headers) returns status, headers and body."""
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                requests.append((self.path, body))
                status, headers, reply = answer(body, self.headers)
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        servers.append(server)
        return f"http://127.0.0.1:{server.server_address[1]}", requests

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(signing, "read_signing_value", lambda path=None: "KEY")
    app = App(str(tmp_path), demo=True)
    server, url = make_server(app)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    token = url.split("#")[1]

    def request(path, method="GET", body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        connection.request(method, path, body, headers={"X-Token": token} | headers)
        reply = connection.getresponse()
        return reply.status, reply.read()

    request.app = app
    yield request
    server.shutdown()
    server.server_close()


@pytest.fixture
def serve_file(monkeypatch):
    """Serve a made-up installer instead of DJI's."""
    servers = []

    def start(data):
        asked = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                asked.append(self.path)
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
        servers.append(server)
        address = f"http://127.0.0.1:{server.server_address[1]}/DJI.pkg"
        monkeypatch.setattr(assistant, "INSTALLER", address)
        return address, asked

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()
