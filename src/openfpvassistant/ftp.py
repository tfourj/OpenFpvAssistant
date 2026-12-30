"""Uploads one file over FTP, through any object that opens connections like tcp.Host does."""

import re

from .transport import TransportError

PORT = 21
CHUNK = 64 * 1024
MAX_LINE = 4096
# The goggles' server takes only these characters.
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.]*")


class FtpError(Exception):
    pass


class Ftp:
    def __init__(self, network, timeout=10.0):
        self._network = network
        self._timeout = timeout
        self._buffer = b""
        self._control = network.connect(PORT)
        try:
            self._reply(220)
        except (FtpError, TransportError):
            self._control.close()
            raise

    def _reply(self, *wanted, timeout=None):
        """Return the text of the next reply if its code is one of those."""
        first = None
        while True:
            while b"\n" not in self._buffer:
                data = self._control.receive(timeout or self._timeout)
                if not data or len(self._buffer) > MAX_LINE:
                    raise FtpError("the FTP server ended the connection")
                self._buffer += data
            line, self._buffer = self._buffer.split(b"\n", 1)
            line = line.decode("ascii", "replace").strip()
            first = first or line[:3]
            if line[:3] == first and line[3:4] != "-":
                break
        if first not in [str(code) for code in wanted]:
            raise FtpError(f"the FTP server answered {line[:80]}")
        return line[4:]

    def _command(self, text, *wanted):
        self._control.send(text.encode("ascii") + b"\r\n")
        return self._reply(*wanted)

    def login(self, user, password):
        for value in (user, password):
            if not value.isascii() or not value.isprintable():
                raise FtpError("the FTP login has unexpected characters")
        try:
            self._command(f"USER {user}", 331)
            self._command(f"PASS {password}", 230)
        except FtpError:
            # Without the reply, which could repeat what was sent.
            raise FtpError("the FTP server refused the login") from None

    def upload(self, name, file, size, progress=lambda done, total: None):
        if not NAME.fullmatch(name):
            raise FtpError("the file name for the upload has unexpected characters")
        self._command("TYPE I", 200)
        found = re.search(r"\((\d+),(\d+),(\d+),(\d+),(\d+),(\d+)\)", self._command("PASV", 227))
        if not found or max(numbers := [int(part) for part in found.groups()]) > 255:
            raise FtpError("the FTP server gave no address for the upload")
        # Only the port is used, so a reply cannot send the file somewhere else.
        data = self._network.connect(numbers[4] << 8 | numbers[5])
        try:
            self._command(f"STOR {name}", 125, 150)
            done = 0
            while chunk := file.read(CHUNK):
                data.send(chunk)
                done += len(chunk)
                progress(done, size)
        finally:
            data.close()
        if done != size:
            raise FtpError("the file changed during the upload")
        self._reply(226, 250, timeout=60.0)

    def close(self):
        self._control.close()
