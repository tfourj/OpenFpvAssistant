"""A small TCP client over Ethernet frames, for the one computer on the other end of the USB cable."""

import secrets
import socket
import struct
import time

from .transport import TransportError

OWN_IP = "192.168.60.1"
GOGGLES_IP = "192.168.60.2"
EVERYONE = b"\xff" * 6
IPV4 = 0x0800
ARP = 0x0806
FIN, SYN, RST, PSH, ACK = 0x01, 0x02, 0x04, 0x08, 0x10
SEGMENT = 1460
WINDOW = 65535
RETRY = 0.5
TRIES = 8


def checksum(data):
    data += b"\0" * (len(data) % 2)
    total = sum(struct.unpack(f">{len(data) // 2}H", data))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def ahead(a, b):
    """How far sequence number a is after b, negative when it is before."""
    return (a - b + 0x80000000 & 0xFFFFFFFF) - 0x80000000


def pack_segment(source, target, ports, sequence, acknowledged, flags, data=b"", options=b"", identity=0):
    """Pack an IPv4 packet with one TCP segment."""
    head = struct.pack(
        ">HHIIBBHHH", *ports, sequence, acknowledged, (20 + len(options)) // 4 << 4, flags, WINDOW, 0, 0,
    ) + options
    pseudo = source + target + struct.pack(">HH", 6, len(head) + len(data))
    segment = head[:16] + struct.pack(">H", checksum(pseudo + head + data)) + head[18:] + data
    ip = struct.pack(">BBHHHBBH", 0x45, 0, 20 + len(segment), identity, 0x4000, 64, 6, 0) + source + target
    return ip[:10] + struct.pack(">H", checksum(ip)) + ip[12:] + segment


def unpack_segment(packet):
    """Return (source, target, ports, sequence, acknowledged, flags, window, data), or None if it is damaged."""
    if len(packet) < 40 or packet[0] >> 4 != 4 or packet[9] != 6:
        return None
    start, total = (packet[0] & 15) * 4, struct.unpack_from(">H", packet, 2)[0]
    if start < 20 or total > len(packet) or total < start + 20 or checksum(packet[:start]):
        return None
    source, target, segment = packet[12:16], packet[16:20], packet[start:total]
    if checksum(source + target + struct.pack(">HH", 6, len(segment)) + segment):
        return None
    ports, (sequence, acknowledged, offset, flags, window) = (
        struct.unpack_from(">HH", segment), struct.unpack_from(">IIBBH", segment, 4),
    )
    data = segment[(offset >> 4) * 4:]
    return source, target, ports, sequence, acknowledged, flags, window, data


class Host:
    """This computer's end of the cable. Runs in one thread and serves any number of connections."""

    def __init__(self, link, own=OWN_IP, peer=GOGGLES_IP):
        self._link = link
        self.own, self.peer = socket.inet_aton(own), socket.inet_aton(peer)
        self._peer_address = None
        self._connections = {}
        self._identity = 0

    def connect(self, port, timeout=5.0):
        self._resolve(timeout)
        own = secrets.choice(range(49152, 65536))
        while own in self._connections:
            own = secrets.choice(range(49152, 65536))
        connection = self._connections[own] = Connection(self, own, port)
        connection.open(timeout)
        return connection

    def forget(self, port):
        self._connections.pop(port, None)

    def _resolve(self, timeout):
        deadline = time.monotonic() + timeout
        while self._peer_address is None:
            if time.monotonic() >= deadline:
                raise TransportError("the goggles do not answer on the USB network")
            self._arp(1, EVERYONE, b"\0" * 6)
            self.poll(RETRY)

    def _arp(self, action, receiver, target):
        body = struct.pack(">HHBBH", 1, IPV4, 6, 4, action) + self._link.address + self.own + target + self.peer
        self._link.send(receiver + self._link.address + struct.pack(">H", ARP) + body)

    def send(self, ports, *segment, **options):
        self._identity = self._identity + 1 & 0xFFFF
        packet = pack_segment(self.own, self.peer, ports, *segment, identity=self._identity, **options)
        self._link.send(self._peer_address + self._link.address + struct.pack(">H", IPV4) + packet)

    def poll(self, timeout):
        """Read once and hand what came to the connections."""
        for frame in self._link.receive(timeout):
            if len(frame) < 14 or frame[:6] not in (self._link.address, EVERYONE):
                continue
            kind, body = struct.unpack_from(">H", frame, 12)[0], frame[14:]
            if kind == ARP and len(body) >= 28 and body[14:18] == self.peer and body[24:28] == self.own:
                self._peer_address = body[8:14]
                if body[7] == 1:
                    self._arp(2, self._peer_address, self._peer_address)
            elif kind == IPV4 and (found := unpack_segment(body)):
                source, target, ports, *rest = found
                connection = self._connections.get(ports[1])
                if (source, target) == (self.peer, self.own) and connection and connection.port == ports[0]:
                    connection.handle(*rest)


class Connection:
    def __init__(self, host, own_port, port):
        self.port = port
        self._host = host
        self._ports = own_port, port
        self._sent = self._confirmed = secrets.randbits(32)
        self._expected = 0
        self._window = SEGMENT
        self._received = bytearray()
        self._open = False
        self.ended = False
        self.broken = False

    def open(self, timeout):
        start = self._sent
        self._sent = start + 1 & 0xFFFFFFFF
        deadline = time.monotonic() + timeout
        options = struct.pack(">BBH", 2, 4, SEGMENT)
        while not self._open and not self.broken and time.monotonic() < deadline:
            self._host.send(self._ports, start, 0, SYN, options=options)
            retry = min(deadline, time.monotonic() + RETRY)
            while not self._open and not self.broken and (left := retry - time.monotonic()) > 0:
                self._host.poll(left)
        if not self._open:
            self._host.forget(self._ports[0])
            why = "refused the connection" if self.broken else "did not answer"
            raise TransportError(f"port {self.port} of the goggles {why}")

    def _acknowledge(self):
        self._host.send(self._ports, self._sent, self._expected, ACK)

    def handle(self, sequence, acknowledged, flags, window, data):
        if not self._open:
            if not flags & ACK or acknowledged != self._sent:
                return
            if flags & RST:
                self.broken = True
            elif flags & SYN:
                self._open = True
                self._confirmed, self._window = acknowledged, window
                self._expected = sequence + 1 & 0xFFFFFFFF
                self._acknowledge()
            return
        if flags & RST:
            self.broken = self.broken or sequence == self._expected
            return
        if flags & ACK and 0 <= ahead(acknowledged, self._confirmed) <= ahead(self._sent, self._confirmed):
            self._confirmed, self._window = acknowledged, window
        # Data that is early or already known is dropped, the acknowledgement makes the goggles send what is missing.
        known = ahead(self._expected, sequence)
        if 0 <= known <= len(data) and not self.ended:
            fresh = data[known:]
            self._received += fresh
            self._expected = self._expected + len(fresh) & 0xFFFFFFFF
            if flags & FIN:
                self.ended = True
                self._expected = self._expected + 1 & 0xFFFFFFFF
        if data or flags & (FIN | SYN):
            self._acknowledge()

    def _check(self):
        if self.broken:
            raise TransportError("the goggles closed the connection")

    def receive(self, timeout=5.0):
        """Return what has arrived, or nothing once the goggles have ended the connection."""
        deadline = time.monotonic() + timeout
        while not self._received and not self.ended:
            self._check()
            if (left := deadline - time.monotonic()) <= 0:
                raise TransportError("the goggles sent nothing in time")
            self._host.poll(left)
        data, self._received = bytes(self._received), bytearray()
        return data

    def send(self, data):
        """Send everything and wait until the goggles have confirmed it."""
        start, done, sent, tries = self._confirmed, 0, 0, 0
        view = memoryview(data)
        while done < len(data):
            self._check()
            # A closed window is still tried with one byte, or its opening could be missed.
            room = self._window or (1 if sent == done else 0)
            while sent < len(data) and sent - done < room:
                part = bytes(view[sent:sent + min(SEGMENT, room - (sent - done))])
                self._host.send(self._ports, start + sent & 0xFFFFFFFF, self._expected, ACK | PSH, part)
                sent += len(part)
                if ahead(start + sent & 0xFFFFFFFF, self._sent) > 0:
                    self._sent = start + sent & 0xFFFFFFFF
            retry = time.monotonic() + RETRY
            before = done
            while done == before and (left := retry - time.monotonic()) > 0:
                self._host.poll(left)
                self._check()
                done = ahead(self._confirmed, start)
            if done == before:
                tries += 1
                if tries == TRIES:
                    raise TransportError("the goggles stopped confirming data")
                sent = done
            else:
                tries, sent = 0, max(sent, done)

    def close(self):
        """End the connection, waiting only shortly for the goggles to do the same."""
        if self._open and not self.broken:
            last = self._sent
            self._sent = last + 1 & 0xFFFFFFFF
            for _ in range(3):
                self._host.send(self._ports, last, self._expected, FIN | ACK)
                retry = time.monotonic() + 0.3
                while not self._closed() and (left := retry - time.monotonic()) > 0:
                    self._host.poll(left)
                if self._closed():
                    break
        self._host.forget(self._ports[0])

    def _closed(self):
        return self.broken or self.ended and self._confirmed == self._sent
