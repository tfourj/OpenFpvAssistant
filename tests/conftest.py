import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from openfpvassistant import account, log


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
