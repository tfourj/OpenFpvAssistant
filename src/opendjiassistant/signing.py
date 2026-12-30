"""Reads the value DJI's server expects in signatures from an installed DJI Assistant 2.

The value is never printed, saved or kept in this repo.
"""

import os
import re
import struct

SERVICE_VARIABLE = "OPENDJI_SERVICE"
DEFAULT_SERVICE = (
    "/Applications/DJI Assistant 2(Consumer Drones Series).app/Contents/MacOS/DJIService"
)
HOST = "https://mydjiflight.dji.com"
CONSTRUCTOR = b"__ZN12DJIServerApiC2Ev"
KEY_LENGTH = 17


class SigningError(Exception):
    pass


def find_symbol(data, wanted):
    """Return (file offset, next symbol's file offset) for a symbol in a thin 64-bit Mach-O."""
    if data[:4] != b"\xcf\xfa\xed\xfe":
        raise SigningError("DJIService is not a thin 64-bit Mach-O file")
    text = symtab = None
    offset = 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<II", data, offset)
        if command == 0x19 and data[offset + 8:offset + 24].rstrip(b"\0") == b"__TEXT":
            text = struct.unpack_from("<QQQ", data, offset + 24)
        elif command == 0x2:
            symtab = struct.unpack_from("<IIII", data, offset + 8)
        offset += size
    if not text or not symtab:
        raise SigningError("DJIService has no symbol table")

    base, text_size, file_offset = text
    symbols_at, count, strings_at, _ = symtab
    start = None
    addresses = set()
    for i in range(count):
        name_at, kind, _, _, value = struct.unpack_from("<IBBHQ", data, symbols_at + i * 16)
        if kind & 0xE0 or not base <= value < base + text_size:
            continue
        addresses.add(value)
        name = strings_at + name_at
        if data[name:name + len(wanted) + 1] == wanted + b"\0":
            start = value
    if start is None:
        raise SigningError("DJIServerApi constructor not found, this Assistant version is not supported")
    end = min((a for a in addresses if a > start), default=start + 0x1000)
    return start - base + file_offset, end - base + file_offset


# The x86_64 instructions that build and decode an obfuscated string.
TOKENS = re.compile(
    rb"\xc6\x00(?P<first>.)"                    # movb $x, (%rax)
    rb"|\xc6\x40\x01(?P<second>.)"              # movb $x, 0x1(%rax)
    rb"|\xbe(?P<byte>.)(?:\0\0\0|\xff\xff\xff)"  # movl $x, %esi
    rb"|(?P<zero>\x31\xf6)"                     # xorl %esi, %esi
    rb"|\x48\x8d\x35(?P<key>.{4})",             # leaq key(%rip), %rsi
    re.DOTALL,
)


def decode_strings(data, start, end):
    """Decode the obfuscated strings built between two file offsets."""
    strings = []
    values = []
    for match in TOKENS.finditer(data, start, end):
        kind = match.lastgroup
        if kind == "first":
            values = [match["first"][0]]
        elif kind == "second" and len(values) == 1:
            values.append(match["second"][0])
        elif kind == "byte" and len(values) > 1:
            values.append(match["byte"][0])
        elif kind == "zero" and len(values) > 1:
            values.append(0)
        elif kind == "key" and len(values) > 2:
            key_at = match.end() + struct.unpack("<i", match["key"])[0]
            key = data[key_at:key_at + KEY_LENGTH]
            if len(key) == KEY_LENGTH:
                strings.append(decode_string(values, key))
            values = []
    return strings


def decode_string(values, key):
    out = bytearray()
    for i, value in enumerate(values):
        turn = i & 7
        rotated = ((value >> turn) | (value << (8 - turn))) & 0xFF
        out.append(rotated ^ key[i % KEY_LENGTH])
    return bytes(out).split(b"\0")[0]


def read_signing_value(path=None):
    path = path or os.environ.get(SERVICE_VARIABLE) or DEFAULT_SERVICE
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as e:
        raise SigningError(f"cannot read DJI Assistant 2: {e}")
    strings = decode_strings(data, *find_symbol(data, CONSTRUCTOR))
    # The constructor builds the signing value first, then the host.
    if len(strings) != 2 or strings[1] != HOST.encode() or not strings[0].isascii():
        raise SigningError("could not read the signing value, this Assistant version is not supported")
    return strings[0].decode("ascii")
