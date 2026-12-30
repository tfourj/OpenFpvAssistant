import base64
import json

import pytest

from opendjiassistant import activation
from opendjiassistant.activation import ActivationError

NONCE = bytes(range(16))
PUSH = b"\x33\x33\0\0\0" + NONCE + b"\1\x04SN12" + b"\0" * 28


def test_answers_with_the_traced_layout():
    request = activation.parse_request(PUSH)
    assert (request.nonce, request.serial) == (NONCE, b"SN12")
    message = activation.build_user_info(request, "12345", 0x01020304)
    assert len(message) == 135
    assert message[:38] == b"\x35\x35\0\0\0\x04SN12" + b"\0" * 28
    assert message[38:54] == NONCE
    assert message[54:58] == b"\4\3\2\1"
    assert message[58:86] == b"\0" * 28
    assert message[86:] == b"\x0512345" + b"\0" * 43


@pytest.mark.parametrize("payload", [b"", PUSH[:54], b"\x36" + PUSH[1:], PUSH[:22] + b"\x21" + PUSH[23:]])
def test_refuses_other_requests(payload):
    with pytest.raises(ValueError):
        activation.parse_request(payload)


@pytest.mark.parametrize("user_id", ["", "a" * 49, "ž", "a\n"])
def test_refuses_bad_user_ids(user_id):
    with pytest.raises(ValueError):
        activation.check_user_id(user_id)


def test_encodes_protobuf():
    # The example from the protobuf documentation, and a string and empty values.
    assert activation.encode_message([(1, 150)]) == bytes.fromhex("089601")
    assert activation.encode_message([(2, "testing"), (3, 0), (4, "")]) == bytes.fromhex("120774657374696e67")
    assert activation.decode_message(bytes.fromhex("089601120774657374696e67")) == {1: [150], 2: [b"testing"]}


@pytest.mark.parametrize("data", ["08", "1205", "120561", "0b", "08" + "ff" * 11])
def test_refuses_broken_protobuf(data):
    with pytest.raises(ValueError):
        activation.decode_message(bytes.fromhex(data))


def test_server_request():
    data = activation.build_server_data([b"one", b"two"], "12345", "zv300", "10.0", "zv300 gl", 1000)
    root = base64.b64decode(data)
    device = b"\x0a\x03one\x0a\x03two\x12\x0512345\x18\x87\x01\x2a\x0410.0\x32\x082.1.43.0\x3a\x08zv300 gl"
    # 2.1.43.0 is packed as 0x02012B00.
    head = b"\x08\x03\x10\x01\x18\x03\x28" + b"\x80\xd6\x84\x10"
    assert root == head + b"\x3a" + bytes([len(device)]) + device + b"\x48\xe8\x07"


def test_signs_the_form():
    # HMAC-SHA1 example from RFC 2202, test case 2.
    assert activation.sign("what do ya want for nothing?", b"Jefe") == "EFFCDF6AE5EB2FA2D27416D5F184DF9C259A7C79"
    body, headers = activation.build_server_request("a+/=", b"key")
    assert body == b"data=a%2B%2F%3D"
    assert headers["Signature"] == activation.sign("data=a+/=", b"key")


def reply(content, status=200):
    root = base64.b64encode(activation.encode_message([(7, content)])).decode()
    return json.dumps({"status": status, "message": root})


def test_reads_the_server_reply():
    assert activation.parse_server_reply(reply(b"\x0a\x03one\x0a\x03two")) == [b"one", b"two"]


@pytest.mark.parametrize("body, step", [
    ("<html>", 2),
    ("[]", 2),
    (reply(b"\x0a\x03one", 401), 2),
    ('{"status": 200}', 3),
    ('{"status": 200, "message": "?"}', 3),
    ('{"status": 200, "message": ""}', 3),
    (reply(b"\x0a\x09one"), 4),
    (reply(b"\x08\x01"), 4),
    (reply(b"\x12\x0212"), 6),
])
def test_refused_or_broken_replies(body, step):
    with pytest.raises(ActivationError) as error:
        activation.parse_server_reply(body)
    assert error.value.step == step
