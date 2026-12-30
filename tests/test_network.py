import io
import random
import socket
import struct
from types import SimpleNamespace

import pytest

from openfpvassistant import rndis, tcp
from openfpvassistant.ftp import Ftp, FtpError
from openfpvassistant.tcp import ACK, ARP, FIN, IPV4, RST, SYN, Host
from openfpvassistant.transport import TransportError

GOGGLES = b"\x02\0\0\0\0\x02"
PC = b"\x02\0\0\0\0\x01"
OWN, PEER = socket.inet_aton(tcp.OWN_IP), socket.inet_aton(tcp.GOGGLES_IP)


class PretendNetwork:
    """The goggles' end of the cable: a server that greets, collects what it gets and can lose frames."""

    address = PC

    def __init__(self, greeting=b"", loss=0.0, port=21, window=3000, answers=True):
        self.greeting, self.loss, self.port, self.window, self.answers = greeting, loss, port, window, answers
        self.random = random.Random(1)
        self.queue, self.got = [], bytearray()
        self.next = 0xFFFFFF00
        self.base = self.next + 1 & 0xFFFFFFFF
        self.expected = self.confirmed = None
        self.finished = False

    def _put(self, kind, body):
        frame = PC + GOGGLES + struct.pack(">H", kind) + body
        if self.random.random() >= self.loss:
            self.queue.insert(self.random.randint(0, len(self.queue)) if self.loss else len(self.queue), frame)
            if self.loss and self.random.random() < 0.1:
                self.queue.append(frame)

    def _tcp(self, ports, sequence, flags, data=b""):
        acknowledged = self.expected or 0
        packet = bytearray(tcp.pack_segment(PEER, OWN, ports, sequence, acknowledged, flags, data))
        self._put(IPV4, bytes(packet))

    def send(self, frame):
        kind, body = struct.unpack_from(">H", frame, 12)[0], frame[14:]
        if kind == ARP:
            if self.answers and body[7] == 1:
                self._put(ARP, body[:6] + b"\0\2" + GOGGLES + PEER + PC + OWN)
            return
        source, target, ports, sequence, acknowledged, flags, _, data = tcp.unpack_segment(body)
        assert (source, target, frame[:6]) == (OWN, PEER, GOGGLES)
        if self.random.random() < self.loss:
            return
        back = ports[::-1]
        if ports[1] != self.port:
            self.expected = sequence + 1 & 0xFFFFFFFF
            self._tcp(back, 0, RST | ACK)
            return
        if flags & SYN:
            self.expected, self.ports = sequence + 1 & 0xFFFFFFFF, back
            self._tcp(back, self.next, SYN | ACK)
            return
        if sequence == self.expected:
            self.got += data
            self.expected = self.expected + len(data) & 0xFFFFFFFF
            if flags & FIN and not self.finished:
                self.finished = True
                self.expected = self.expected + 1 & 0xFFFFFFFF
        self.confirmed = acknowledged
        done = tcp.ahead(acknowledged, self.base)
        if data or flags & FIN:
            self._tcp(back, acknowledged, ACK)
        self._greet(back, done)

    def _greet(self, ports, done):
        self.ports, self.done = ports, done
        for at in range(max(done, 0), len(self.greeting), 700):
            self._tcp(ports, self.base + at & 0xFFFFFFFF, ACK, self.greeting[at:at + 700])
        if self.finished and done <= len(self.greeting):
            self._tcp(ports, self.base + len(self.greeting) & 0xFFFFFFFF, FIN | ACK)

    def receive(self, timeout):
        if self.queue:
            return [self.queue.pop(0)]
        if self.expected is not None and self.confirmed is None and self.loss:
            self._tcp(self.ports, self.next, SYN | ACK)
        elif self.confirmed is not None and tcp.ahead(self.confirmed, self.base) < len(self.greeting):
            self._greet(self.ports, self.done)
        return []


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(tcp, "RETRY", 0.01)
    monkeypatch.setattr(tcp, "TRIES", 50)


def read(connection, size):
    data = b""
    while len(data) < size:
        data += connection.receive(2)
    return data


def test_checksum_of_known_header():
    header = bytes.fromhex("450000730000400040110000c0a80001c0a800c7")
    assert tcp.checksum(header) == 0xB861


def test_damaged_segment_is_dropped():
    packet = tcp.pack_segment(OWN, PEER, (50000, 21), 1, 2, ACK, b"hello")
    assert tcp.unpack_segment(packet)[-1] == b"hello"
    for at in range(len(packet)):
        damaged = packet[:at] + bytes([packet[at] ^ 1]) + packet[at + 1:]
        assert tcp.unpack_segment(damaged) is None
        assert tcp.unpack_segment(packet[:at]) is None


@pytest.mark.parametrize("loss", [0.0, 0.2])
def test_data_arrives_whole_both_ways(loss):
    network = PretendNetwork(bytes(range(256)) * 20, loss)
    connection = Host(network).connect(21)
    assert read(connection, 5120) == network.greeting
    sent = random.Random(2).randbytes(50_000)
    connection.send(sent)
    assert bytes(network.got) == sent
    connection.close()
    assert network.finished


class PretendFtp:
    """Two connections at once, one for commands and one for the file."""

    address = PC

    def __init__(self, loss):
        self.control = PretendNetwork(b"220 Hello!\r\n", loss)
        self.data = PretendNetwork(b"", loss, port=40001)
        self.answered = 0
        self.stored = False

    def send(self, frame):
        body = frame[14:]
        port = struct.unpack_from(">H", body, 22)[0] if frame[12:14] == b"\x08\0" else 21
        (self.data if port == 40001 else self.control).send(frame)
        lines = bytes(self.control.got).split(b"\r\n")[:-1]
        for line in lines[self.answered:]:
            self.answered += 1
            self.control.greeting += {
                b"USER": b"331 Please specify password", b"PASS": b"230 OK", b"TYPE": b"200 OK",
                b"PASV": b"227 PASV ok (192,168,60,2,156,65)", b"STOR": b"150 Ready",
            }[line[:4]] + b"\r\n"
        if self.data.finished and not self.stored:
            self.stored = True
            self.control.greeting += b"226 OK\r\n"

    def receive(self, timeout):
        return self.data.receive(timeout) or self.control.receive(timeout)


@pytest.mark.parametrize("loss", [0.0, 0.1])
def test_upload_over_the_network(loss):
    network = PretendFtp(loss)
    client = Ftp(Host(network))
    client.login("demo", "demo")
    data = random.Random(3).randbytes(100_000)
    client.upload("update.tar", io.BytesIO(data), len(data))
    client.close()
    assert bytes(network.data.got) == data
    assert network.control.finished


def test_upload_name_and_login_are_checked():
    client = Ftp(Host(PretendFtp(0.0)))
    with pytest.raises(FtpError):
        client.login("demo\r\nSTOR x", "demo")
    client.login("demo", "demo")
    for name in ("../x", "/x", "a\r\nDELE b", ""):
        with pytest.raises(FtpError):
            client.upload(name, io.BytesIO(b""), 0)


def test_closed_port_and_silent_goggles():
    with pytest.raises(TransportError, match="refused"):
        Host(PretendNetwork()).connect(22)
    with pytest.raises(TransportError, match="do not answer"):
        Host(PretendNetwork(answers=False)).connect(21, timeout=0.05)


def test_receive_gives_up():
    connection = Host(PretendNetwork()).connect(21)
    with pytest.raises(TransportError, match="nothing in time"):
        connection.receive(0.02)


def test_frames_are_packed_for_usb():
    frame = bytes(100)
    assert rndis.unpack_frames(rndis.pack_frame(frame) + rndis.pack_frame(b"x" * 60)) == [frame, b"x" * 60]
    assert len(rndis.pack_frame(bytes(512 - rndis.HEADER))) == 513
    assert rndis.unpack_frames(rndis.pack_frame(frame)[:-1]) == []
    assert rndis.unpack_frames(b"\1" * 200) == []


class PretendDevice:
    """Answers the setup messages of the network interface."""

    def __init__(self, status=0):
        self.status, self.kinds = status, []

    def get_active_configuration(self):
        return None

    def is_kernel_driver_active(self, number):
        return False

    def ctrl_transfer(self, kind, request, value, index, data, timeout):
        if kind == 0x21:
            self.message = struct.unpack_from("<3I", data)
            self.kinds.append(self.message[0])
            return len(data)
        kind, _, number = self.message
        body = struct.pack("<2I", 6, 16) + PC if kind == rndis.QUERY else b""
        return struct.pack("<4I", kind | rndis.REPLY, 16 + len(body), number, self.status) + body


@pytest.fixture
def usb_util(monkeypatch):
    import usb.util

    calls = []
    endpoints = [SimpleNamespace(bEndpointAddress=e) for e in (rndis.READ, rndis.WRITE)]
    monkeypatch.setattr(usb.util, "find_descriptor", lambda *args, **values: endpoints)
    monkeypatch.setattr(usb.util, "claim_interface", lambda device, number: calls.append(("claim", number)))
    monkeypatch.setattr(usb.util, "release_interface", lambda device, number: calls.append(("release", number)))
    monkeypatch.setattr(usb.util, "dispose_resources", lambda device: calls.append(("dispose",)))
    return calls


def test_link_opens_and_closes(usb_util):
    device = PretendDevice()
    link = rndis.RndisLink(device)
    assert link.address == PC
    link.close()
    assert device.kinds == [rndis.INITIALIZE, rndis.QUERY, rndis.SET, rndis.HALT]
    assert usb_util == [("claim", 0), ("claim", 1), ("release", 0), ("release", 1), ("dispose",)]


def test_link_is_released_when_refused(usb_util):
    with pytest.raises(TransportError, match="refused"):
        rndis.RndisLink(PretendDevice(status=0xC0000001))
    assert ("release", 0) in usb_util and ("release", 1) in usb_util


class LinuxDevice(PretendDevice):
    """Has the system's network driver on both interfaces, which leaves them together."""

    def __init__(self, calls, status=0):
        super().__init__(status)
        self.calls, self.active = calls, True

    def is_kernel_driver_active(self, number):
        return self.active

    def detach_kernel_driver(self, number):
        self.active = False
        self.calls.append(("detach", number))

    def attach_kernel_driver(self, number):
        self.active = True
        self.calls.append(("attach", number))


@pytest.mark.parametrize("status", [0, 0xC0000001])
def test_linux_driver_is_taken_off_and_put_back(usb_util, monkeypatch, status):
    monkeypatch.setattr(rndis.sys, "platform", "linux")
    device = LinuxDevice(usb_util, status)
    if status:
        with pytest.raises(TransportError, match="refused"):
            rndis.RndisLink(device)
    else:
        rndis.RndisLink(device).close()
    assert usb_util == [
        ("detach", 0), ("claim", 0), ("claim", 1), ("release", 0), ("release", 1), ("attach", 0), ("dispose",),
    ]
