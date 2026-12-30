"""Reads the DJI user ID from Assistant's settings on this Mac. The login token and email are not used."""

import os
import plistlib
import struct

from . import signing
from .activation import check_user_id
from .aes import decrypt

SETTINGS = "~/Library/Preferences/com.dji-dji-assistant-2-consumer.Accounts.plist"
LOAD_PROFILE = b"__ZN8DJILogin17load_user_profileEv"


class AccountError(Exception):
    pass


def decrypt_setting(key, text):
    """Assistant adds a last block that starts with the number of bytes to drop."""
    data = decrypt(key, bytes.fromhex(text))
    if len(data) < 32:
        raise ValueError("too short")
    drop = struct.unpack_from("<Q", data, len(data) - 16)[0]
    if not 16 <= drop < 32 or any(data[-8:]):
        raise ValueError("wrong padding")
    return data[:-drop]


def read_user_id(service=None, settings=None):
    try:
        with open(os.path.expanduser(settings or SETTINGS), "rb") as f:
            values = plistlib.load(f)
    except FileNotFoundError:
        raise AccountError("no DJI account found, sign in to DJI Assistant 2 first")
    except (OSError, ValueError) as e:
        raise AccountError(f"cannot read Assistant's settings: {e}")
    stored = values.get("user_id")
    if not values.get("login_status") or not isinstance(stored, str) or not stored:
        raise AccountError("not signed in, sign in to DJI Assistant 2 first")
    # The function builds the key for the token first and the one for the user ID second.
    strings = signing.read_strings(signing.service_path(service), LOAD_PROFILE)
    if len(strings) != 2 or not all(signing.SECRET.fullmatch(s) for s in strings):
        raise signing.SigningError("could not read the settings key, this Assistant version is not supported")
    try:
        return check_user_id(decrypt_setting(strings[1], stored).decode("ascii"))
    except ValueError:
        # Not chained, since the original error could contain part of the value.
        raise AccountError("the stored user ID has an unknown layout") from None
