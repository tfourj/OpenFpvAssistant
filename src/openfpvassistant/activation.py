"""Activation messages for protocol 3 and the server request around them. See docs/protocol.md."""

import base64
import binascii
import hashlib
import hmac
import json
import struct
from dataclasses import dataclass
from urllib.parse import quote

from .device import DeviceError

REQUEST = 0x33
USER_INFO = 0x35
VERIFY_INFO = 0x36
BLOCK_SIZE = 154
MODULE_OFFSET = 38
MAX_USER_ID = 48
APP_VERSION = "2.1.43.0"
ENCRYPTION_AES = 1
PLATFORM_PC = 3

# Product type, sub type and device name, from Assistant's settings for each product. The sub type is the activation
# module, 4 << 5 | 0x1C on goggles and 4 << 5 | 8 on an Air Unit.
PRODUCT_TYPES = {
    "zv300": (135, 156, "zv300_gl"),
    "zv902": (153, 156, "zv902_gl"),
    "za530": (140, 136, "za530"),
    "za5305": (141, 136, "za5305"),
}
# Those an activation was tried on.
TRIED_PRODUCTS = ("zv300",)

STEPS = {
    1: "the device sent no activation blocks, so nothing was sent to DJI",
    2: "the server did not accept the request",
    3: "the server's reply could not be read",
    4: "the activation data in the server's reply could not be read",
    5: "the device refused an activation block",
    6: "the server's reply had no activation blocks",
}


class ActivationError(DeviceError):
    def __init__(self, step, detail=None):
        super().__init__(STEPS[step] + (f": {detail}" if detail else ""))
        self.step = step


@dataclass(frozen=True)
class ActivationRequest:
    nonce: bytes
    serial: bytes


def parse_request(payload):
    if len(payload) < 55 or payload[0] != REQUEST:
        raise ValueError("not an activation request")
    length = payload[22]
    if length > 32:
        raise ValueError("the serial number is too long")
    return ActivationRequest(payload[5:21], payload[23:23 + length])


def check_user_id(user_id):
    if not 0 < len(user_id) <= MAX_USER_ID or not user_id.isascii() or not user_id.isprintable():
        raise ValueError(f"the user ID must be 1 to {MAX_USER_ID} plain characters")
    return user_id


def build_user_info(request, user_id, now):
    user = check_user_id(user_id).encode("ascii")
    # Assistant leaves the 28 bytes after the time unset, so they are zero here.
    return struct.pack("<BI", USER_INFO, USER_INFO) + struct.pack(
        "<B32s16sI28xB48s", len(request.serial), request.serial, request.nonce, now, len(user), user,
    )


def block_module(block):
    if len(block) != BLOCK_SIZE or block[0] != VERIFY_INFO:
        raise ValueError("not an activation block")
    return block[MODULE_OFFSET]


def _varint(value):
    out = bytearray()
    while value > 0x7F:
        out.append(value & 0x7F | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


def encode_message(fields):
    """Encode (number, value) pairs as protobuf. Empty values are left out, as in proto3."""
    out = b""
    for number, value in fields:
        if isinstance(value, str):
            value = value.encode()
        if isinstance(value, bytes):
            out += _varint(number << 3 | 2) + _varint(len(value)) + value if value else b""
        elif value:
            out += _varint(number << 3) + _varint(value)
    return out


def _read_varint(data, at):
    value = 0
    for shift in range(0, 70, 7):
        if at >= len(data):
            break
        value |= (data[at] & 0x7F) << shift
        at += 1
        if not data[at - 1] & 0x80:
            return value, at
    raise ValueError("bad number in the message")


def decode_message(data):
    """Return {number: [values]} for a protobuf message."""
    fields = {}
    at = 0
    while at < len(data):
        tag, at = _read_varint(data, at)
        kind = tag & 7
        if kind == 0:
            value, at = _read_varint(data, at)
        elif kind in (1, 2, 5):
            size = {1: 8, 5: 4}.get(kind)
            if size is None:
                size, at = _read_varint(data, at)
            value = data[at:at + size]
            at += size
            if len(value) != size:
                raise ValueError("the message is cut off")
        else:
            raise ValueError("unknown field type in the message")
        fields.setdefault(tag >> 3, []).append(value)
    return fields


def pack_version(text):
    return int.from_bytes(bytes(int(part) for part in text.split(".")), "big")


def build_server_data(blocks, user_id, product, package, now):
    product_type, sub_type, name = PRODUCT_TYPES[product]
    device = encode_message([
        *((1, block) for block in blocks),
        (2, check_user_id(user_id)), (3, product_type), (4, sub_type),
        (5, package), (6, APP_VERSION), (7, name),
    ])
    root = encode_message([
        (1, 3), (2, ENCRYPTION_AES), (3, PLATFORM_PC),
        (5, pack_version(APP_VERSION)), (7, device), (9, now),
    ])
    return base64.b64encode(root).decode()


def sign(text, key):
    return hmac.new(key, text.encode(), hashlib.sha1).hexdigest().upper()


def build_server_request(data, key):
    """Return the form body and headers Assistant would post."""
    # The signature covers the form before it is escaped.
    signature = sign(f"data={data}", key)
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Signature": signature}
    return f"data={quote(data, safe='')}".encode(), headers


def parse_server_reply(body):
    """Return the blocks to write to the goggles."""
    try:
        reply = json.loads(body)
        status = reply["status"]
    except (ValueError, KeyError, TypeError):
        raise ActivationError(2, "unknown reply")
    if status != 200:
        raise ActivationError(2, f"status {status}")
    try:
        root = decode_message(base64.b64decode(reply["message"], validate=True))
        content = root[7][-1]
        if not isinstance(content, bytes):
            raise ValueError
    except (KeyError, TypeError, ValueError, binascii.Error):
        raise ActivationError(3)
    try:
        blocks = decode_message(content).get(1, [])
        if not all(isinstance(block, bytes) for block in blocks):
            raise ValueError
    except ValueError:
        raise ActivationError(4)
    if not blocks or not all(blocks):
        raise ActivationError(6)
    return blocks
