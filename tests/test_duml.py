import pytest

from openfpvassistant.duml import Address, Decoder, Packet, crc8


def packet(sequence=7, payload=b"abc"):
    return Packet(Address(0x0A, 1), Address(0x1F), sequence, 0x40, 0, 1, payload)


def test_known_header_checksum():
    assert crc8(b"\x55\x0d\x04") == 0x33


def test_layout():
    raw = packet(payload=b"").pack()
    assert raw[:11] == bytes.fromhex("550d04332a1f0700400001")
    assert len(raw) == 13


def test_round_trip_in_single_bytes():
    decoder = Decoder()
    found = [p for byte in packet().pack() for p in decoder.feed(bytes([byte]))]
    assert found == [packet()]


def test_skips_noise_and_damaged_packets():
    damaged = bytearray(packet(1).pack())
    damaged[-3] ^= 1
    stream = b"\x00\x55\x12" + bytes(damaged) + b"\x55" + packet(2).pack() + packet(3).pack()
    assert [p.sequence for p in Decoder().feed(stream)] == [2, 3]


def test_refuses_long_payload():
    with pytest.raises(ValueError):
        packet(payload=b"x" * 1011).pack()
