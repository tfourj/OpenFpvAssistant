"""Keeps the DJI user ID from a sign in here, or reads it from Assistant's settings on this Mac."""

import contextlib
import json
import os
import plistlib
import struct
import sys
import uuid

from . import log, login, outgoing, signing
from .activation import check_user_id
from .aes import decrypt

SETTINGS = "~/Library/Preferences/com.dji-dji-assistant-2-consumer.Accounts.plist"
LOAD_PROFILE = b"__ZN8DJILogin17load_user_profileEv"

# The device ID of a sign in that waits for its captcha, if it is only used once.
_captcha_device_id = None


class AccountError(Exception):
    pass


def account_file():
    if sys.platform == "darwin":
        folder = "~/Library/Application Support"
    elif sys.platform == "win32":
        folder = os.environ.get("APPDATA") or "~"
    else:
        folder = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return os.path.join(os.path.expanduser(folder), "OpenFpvAssistant", "account.json")


def reply_file():
    return os.path.join(os.path.dirname(account_file()), "activation-reply.json")


def log_file():
    return os.path.join(os.path.dirname(account_file()), "log.txt")


def firmware_folder():
    return os.path.join(os.path.dirname(account_file()), "firmware")


def cache_folder():
    return os.path.join(os.path.dirname(account_file()), "cache")


def settings_file():
    return os.path.join(os.path.dirname(account_file()), "settings.json")


def assistant_folder():
    return os.path.join(os.path.dirname(account_file()), "assistant")


def _load():
    try:
        with open(account_file(), encoding="utf-8") as f:
            values = json.load(f)
    except (OSError, ValueError):
        return {}
    return values if isinstance(values, dict) else {}


def _save(values):
    write_private(account_file(), json.dumps(values).encode())


def write_private(path, data):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    draft = f"{path}.{uuid.uuid4().hex}"
    try:
        # Only this computer's user can read the file.
        with open(os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(data)
        os.replace(draft, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.remove(draft)


def shorten(name):
    """Return enough of an email address or phone number to recognize it."""
    name, at, host = name.strip().partition("@")
    return f"{name[:2] if len(name) > 4 else name[:1]}•••{at}{host}"


def _sign_in_as_new(name, password, key, solved):
    """Sign in with a device ID that is not used again, except to go on after a captcha."""
    global _captcha_device_id
    device_id = _captcha_device_id if solved and _captcha_device_id else str(uuid.uuid4())
    _captcha_device_id = None
    try:
        return login.sign_in(name, password, device_id, key, solved)
    except login.CaptchaNeeded:
        _captcha_device_id = device_id
        raise


def sign_in(name, password, service=None, solved=None):
    """Sign in to DJI and save the user ID and shortened name, never the password, full name or login token."""
    key = login.read_login_key(service)
    if outgoing.chosen()["new_device_id"]:
        user_id = _sign_in_as_new(name, password, key, solved)
        _save({"user_id": user_id, "name": shorten(name)})
        return
    # As with Assistant, the device ID stays the same, but it is a random one.
    device_id = _load().get("device_id")
    if not isinstance(device_id, str) or not device_id:
        device_id = str(uuid.uuid4())
        _save({"device_id": device_id})
    user_id = login.sign_in(name, password, device_id, key, solved)
    _save({"device_id": device_id, "user_id": user_id, "name": shorten(name)})


def sign_out():
    values = _load()
    values.pop("name", None)
    if values.pop("user_id", None) is not None:
        _save(values)


def saved_user_id():
    try:
        return check_user_id(_load()["user_id"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def current_user_id(service=None):
    """Return (user ID, source). A sign in here is used first, unless Assistant's account was chosen."""
    user_id, source = saved_user_id(), "app"
    if not user_id or _load().get("use") == "assistant":
        # Never the other account instead, since an activation links goggles to it.
        user_id, source = read_user_id(service), "assistant"
    log.hide(user_id)
    return user_id, source


def available(service=None):
    """Return the sources that have an account."""
    sources = ["app"] if saved_user_id() else []
    with contextlib.suppress(AccountError, signing.SigningError):
        read_user_id(service)
        sources.append("assistant")
    return sources


def names(settings=None):
    """Return the shortened name of each account that has one."""
    found = {"app": _load().get("name")}
    with contextlib.suppress(OSError, ValueError):
        with open(os.path.expanduser(settings or SETTINGS), "rb") as f:
            email = plistlib.load(f).get("email")
        found["assistant"] = shorten(email) if isinstance(email, str) and email.strip() else None
    return {source: name for source, name in found.items() if isinstance(name, str) and name}


def use(source, service=None):
    """Choose between the account signed in here and the one from Assistant."""
    if source not in available(service):
        raise AccountError("that account is not signed in")
    values = _load()
    values.pop("use", None)
    if source == "assistant":
        values["use"] = source
    _save(values)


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
    """Read it from Assistant's settings. The login token there is not used."""
    try:
        with open(os.path.expanduser(settings or SETTINGS), "rb") as f:
            values = plistlib.load(f)
    except FileNotFoundError:
        raise AccountError("no DJI account found, sign in first")
    except (OSError, ValueError) as e:
        raise AccountError(f"cannot read Assistant's settings: {e}")
    stored = values.get("user_id")
    if not values.get("login_status") or not isinstance(stored, str) or not stored:
        raise AccountError("not signed in, sign in first")
    # The function builds the key for the token first and the one for the user ID second.
    strings = signing.read_strings(signing.service_path(service), LOAD_PROFILE)
    if len(strings) != 2 or not all(signing.SECRET.fullmatch(s) for s in strings):
        raise signing.SigningError("could not read the settings key, this Assistant version is not supported")
    try:
        return check_user_id(decrypt_setting(strings[1], stored).decode("ascii"))
    except ValueError:
        # Not chained, since the original error could contain part of the value.
        raise AccountError("the stored user ID has an unknown layout") from None
