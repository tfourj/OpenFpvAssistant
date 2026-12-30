"""Signs in to a DJI account the way DJI Assistant 2 does and returns only the user ID."""

import base64
import hashlib
import hmac
import http.client
import json
import platform
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from . import signing
from .activation import APP_VERSION, check_user_id

HOST = "https://account-api.dji.com"
PATH = "/apis/apprest/v1/user_login"
APP_ID = "DjiAssistantConsumer"
REFRESH = b"__ZN23tagCOMMON_HEADER_PARAMS7refreshEv"
KEY = re.compile(rb"[0-9A-Za-z-]{36}")
MAX_FIELD = 256
MAX_REPLY = 1024 * 1024
TIMEOUT = 30.0
CAPTCHA = (
    "DJI asks for a captcha, which this app cannot show. "
    "Sign in with DJI Assistant 2 and it will use that account"
)

# The meanings come from Assistant's login form.
REFUSALS = {
    305: "wrong password",
    502: "wrong email address",
    515: "wrong email address or password",
    521: "the account is locked, try again later or reset the password on DJI's website",
    523: "the account is locked, try again later or reset the password on DJI's website",
    524: CAPTCHA,
    526: CAPTCHA,
    604: CAPTCHA,
    605: CAPTCHA,
}


class LoginError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def read_login_key(service=None):
    strings = signing.read_strings(signing.service_path(service), REFRESH)
    # The first one is for DJI's normal server, the others are for test servers.
    if len(strings) != 4 or not all(KEY.fullmatch(s) for s in strings):
        raise signing.SigningError("could not read the login key, this Assistant version is not supported")
    return strings[0]


def build_headers(key, device_id, invoke_id, now_ms):
    system = platform.mac_ver()[0] or "14.0"
    signed = {
        "AppId-Mc": APP_ID,
        "ClientName-Mc": f"mac-{system}-{APP_VERSION}",
        "DeviceId-Mc": device_id,
        "InvokeId-Mc": invoke_id,
        "Timestamp-Mc": str(now_ms),
    }
    text = "".join(name + value for name, value in signed.items())
    signature = base64.b64encode(hmac.new(key, text.encode(), hashlib.sha1).digest()).decode()
    return signed | {
        "Sign-Mc": signature,
        "X-APP-locale": "en_US",
        "X-APP-SDK-Version": f"macOS-{system}-{APP_VERSION}",
        "X-Risk-Version": "1.0",
        "X-DJI-SDK-Version": f"{APP_ID}-{APP_VERSION}",
        "Content-Type": "application/x-www-form-urlencoded",
    }


def parse_reply(raw):
    try:
        reply = json.loads(raw)
        code = reply["code"]
        if code == 0:
            return check_user_id(str(reply["data"]["user_id"]))
    except (ValueError, KeyError, TypeError):
        # Not chained, since the reply can hold a login token.
        raise LoginError("DJI's server sent an unknown reply") from None
    if not isinstance(code, int):
        raise LoginError("DJI's server sent an unknown reply")
    raise LoginError(REFUSALS.get(code, f"DJI refused the sign in, code {code}"))


def sign_in(account, password, device_id, key, host=HOST):
    """Send the login once and return the user ID. The password and login token are not kept."""
    account = account.strip()
    if not account or not password:
        raise LoginError("enter an email address and a password")
    if len(account) > MAX_FIELD or len(password) > MAX_FIELD:
        raise LoginError("the email address or password is too long")
    # Assistant sends 86 for Chinese phone numbers and nothing for email addresses.
    area = "86" if re.fullmatch(r"1\d{10}", account) else ""
    form = {"areaCode": area, "userName": account, "password": password}
    headers = build_headers(key, device_id, str(uuid.uuid4()), int(time.time() * 1000))
    request = urllib.request.Request(host + PATH, urllib.parse.urlencode(form).encode(), headers, method="POST")
    try:
        # A redirect could send the password somewhere else.
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=TIMEOUT) as response:
            raw = response.read(MAX_REPLY + 1)
    except urllib.error.HTTPError as e:
        e.close()
        raise LoginError(f"DJI's server returned HTTP {e.code}") from None
    except (OSError, http.client.HTTPException) as e:
        raise LoginError(f"cannot reach DJI's server: {e}") from None
    if len(raw) > MAX_REPLY:
        raise LoginError("the reply is larger than expected")
    return parse_reply(raw)
