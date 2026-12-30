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

from . import log, signing
from .activation import APP_VERSION, check_user_id

HOST = "https://account-api.dji.com"
LOGIN = "/apis/apprest/v1/user_login"
INIT = "/apis/apprest/v1/init_data"
VALIDATE = "/apis/apprest/v1/validate_captcha"
MODULE = "AppLogin"
APP_ID = "DjiAssistantConsumer"
REFRESH = b"__ZN23tagCOMMON_HEADER_PARAMS7refreshEv"
KEY = re.compile(rb"[0-9A-Za-z-]{36}")
SITE_KEY = re.compile(r"[0-9A-Za-z_-]{20,100}")
MAX_FIELD = 256
MAX_CAPTCHA = 12 * 1024
MAX_REPLY = 1024 * 1024
TIMEOUT = 30.0
CAPTCHA = (
    "DJI asks for a kind of captcha this app cannot show. "
    "Sign in with DJI Assistant 2 and it will use that account"
)

# The meanings come from Assistant's login form.
REFUSALS = {
    305: "wrong password",
    502: "wrong email address",
    515: "wrong email address or password",
    521: "the account is locked, try again later or reset the password on DJI's website",
    523: "the account is locked, try again later or reset the password on DJI's website",
    524: "the captcha was not accepted, try again",
    526: "the captcha was not accepted, try again",
}
NEEDS_CAPTCHA = (604, 605)


class LoginError(Exception):
    pass


class CaptchaNeeded(LoginError):
    """The user has to solve Google's captcha for this site key first."""

    def __init__(self, site_key):
        super().__init__("DJI asks for a captcha, sign in from the app window")
        self.site_key = site_key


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
    """Return the code and data of a reply."""
    try:
        reply = json.loads(raw)
        code = reply["code"]
    except (ValueError, KeyError, TypeError):
        code = None
    if not isinstance(code, int):
        # Not chained, since the reply can hold a login token.
        raise LoginError("DJI's server sent an unknown reply") from None
    return code, reply.get("data")


class Session:
    """The requests of one sign in. Nothing from them is kept."""

    def __init__(self, device_id, key, host=HOST):
        self._device_id = device_id
        self._key = key
        self._host = host

    def post(self, path, form):
        headers = build_headers(self._key, self._device_id, str(uuid.uuid4()), int(time.time() * 1000))
        body = urllib.parse.urlencode(form).encode()
        log.add("web", f"POST {self._host}{path} with {', '.join(form)}")
        request = urllib.request.Request(self._host + path, body, headers, method="POST")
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
        code, data = parse_reply(raw)
        log.add("web", f"reply from {path}: code {code}, {len(raw)} bytes")
        return code, data

    def captcha(self):
        """Return whether DJI wants a captcha before any sign in, and the one it wants."""
        data = self.post(INIT, {"captchaModule": MODULE})[1]
        try:
            config = data["captchaConfig"][MODULE]
            return bool(config.get("captchaSwitch")), config["captchaList"][0]
        except (KeyError, IndexError, TypeError, AttributeError):
            return False, None

    def ticket(self, solved):
        """Exchange a solved captcha for the ticket that goes with the sign in."""
        form = {"captchaType": "googleCaptcha", "captchaModule": MODULE, "gRecaptchaResponse": solved}
        code, data = self.post(VALIDATE, form)
        if code != 0:
            raise LoginError(f"DJI did not accept the captcha, code {code}")
        ticket = data.get("captchaTicket") if isinstance(data, dict) else None
        if not isinstance(ticket, str) or not ticket:
            raise LoginError("DJI's server sent an unknown reply")
        return ticket


def captcha_error(captcha):
    try:
        site_key = captcha["sdkConfig"]["google.siteKey"]
        if captcha["captchaType"] == "googleCaptcha" and SITE_KEY.fullmatch(site_key):
            return CaptchaNeeded(site_key)
    except (KeyError, TypeError):
        pass
    return LoginError(CAPTCHA)


def sign_in(account, password, device_id, key, solved=None, host=HOST):
    """Sign in once and return the user ID. The password and login token are not kept."""
    account = account.strip()
    if not account or not password:
        raise LoginError("enter an email address and a password")
    if len(account) > MAX_FIELD or len(password) > MAX_FIELD:
        raise LoginError("the email address or password is too long")
    if solved is not None and not 0 < len(solved) <= MAX_CAPTCHA:
        raise LoginError("the captcha result is not valid")
    log.hide(account)
    session = Session(device_id, key, host)
    # Assistant sends 86 for Chinese phone numbers and nothing for email addresses.
    area = "86" if re.fullmatch(r"1\d{10}", account) else ""
    form = {"areaCode": area, "userName": account, "password": password}
    if solved:
        form["captchaTicket"] = session.ticket(solved)
    else:
        # The password is only sent once a captcha DJI asks for is solved.
        needed, captcha = session.captcha()
        if needed:
            raise captcha_error(captcha)
    code, data = session.post(LOGIN, form)
    if code in NEEDS_CAPTCHA:
        raise captcha_error(session.captcha()[1])
    if code != 0:
        raise LoginError(REFUSALS.get(code, f"DJI refused the sign in, code {code}"))
    try:
        return check_user_id(str(data["user_id"]))
    except (ValueError, KeyError, TypeError):
        raise LoginError("DJI's server sent an unknown reply") from None
