import json
import stat
import urllib.parse

import pytest

from openfpvassistant import account, cli, login, outgoing, signing
from openfpvassistant.account import AccountError
from openfpvassistant.login import LoginError

KEY = b"01234567-89ab-cdef-0123-456789abcdef"
TOKEN = "secret-login-token"
SITE_KEY = "6Lpretend-site_key-0123456789"
NO_CAPTCHA = {"captchaConfig": {"AppLogin": {"captchaSwitch": False, "captchaList": []}}}
GOOGLE = [{"captchaType": "googleCaptcha", "sdkConfig": {"google.siteKey": SITE_KEY}}]
ACCEPTED = json.dumps({"code": 0, "data": {"user_id": "1234567890123456789", "token": TOKEN}}).encode()


@pytest.fixture
def dji(serve, monkeypatch):
    """Point sign in at a local server that sends the given replies."""
    monkeypatch.setattr(login, "read_login_key", lambda service=None: KEY)
    send = login.sign_in

    def start(reply=ACCEPTED, status=200, headers=None, init=NO_CAPTCHA, ticket=None):
        seen = []

        def answer(body, sent):
            form = urllib.parse.parse_qs(body.decode(), keep_blank_values=True)
            if "password" in form:
                seen.append((form, sent))
                return status, headers or {}, reply
            if "gRecaptchaResponse" in form:
                assert form["captchaType"] == ["googleCaptcha"] and form["captchaModule"] == ["AppLogin"]
                found = {"code": 0, "data": {"captchaTicket": ticket}} if ticket else {"code": 526}
                return 200, {}, json.dumps(found).encode()
            assert form == {"captchaModule": ["AppLogin"]}
            return 200, {}, json.dumps({"code": 0, "data": init}).encode()

        address, _ = serve(answer)
        monkeypatch.setattr(login, "sign_in", lambda *args: send(*args, host=address))
        return seen

    return start


def test_headers_are_signed_like_assistant(monkeypatch):
    monkeypatch.setattr(login.platform, "mac_ver", lambda: ("15.1", None, None))
    headers = login.build_headers(b"key", "device", "invoke", 1000)
    assert headers["ClientName-Mc"] == "mac-15.1-2.1.43.0"
    # printf %s 'AppId-Mc...' | openssl dgst -sha1 -hmac key -binary | base64
    assert headers["Sign-Mc"] == "9Nk9dPdQbLrTugHOowq/P2F+xfQ="
    assert headers["X-APP-SDK-Version"] == "macOS-15.1-2.1.43.0"
    assert headers["X-DJI-SDK-Version"] == "DjiAssistantConsumer-2.1.43.0"


def test_sign_in_saves_only_the_user_id_and_a_shortened_name(dji, account_file):
    seen = dji()
    account.sign_in(" pilot@example.com ", "pass word&=+ž")
    [(form, headers)] = seen
    assert form == {"areaCode": [""], "userName": ["pilot@example.com"], "password": ["pass word&=+ž"]}
    saved = json.loads(account_file.read_text())
    name = "pi•••@example.com"
    assert saved == {"device_id": headers["DeviceId-Mc"], "user_id": "1234567890123456789", "name": name}
    assert stat.S_IMODE(account_file.stat().st_mode) == 0o600
    assert list(account_file.parent.iterdir()) == [account_file]
    assert account.current_user_id() == ("1234567890123456789", "app")
    assert account.names() == {"app": name}
    account.sign_out()
    assert account.names() == {} and "pi•" not in account_file.read_text()


def test_keeps_the_device_id(dji):
    seen = dji()
    for _ in range(2):
        account.sign_in("a@example.com", "x")
        account.sign_out()
    assert seen[0][1]["DeviceId-Mc"] == seen[1][1]["DeviceId-Mc"]
    assert seen[0][1]["InvokeId-Mc"] != seen[1][1]["InvokeId-Mc"]


def test_new_device_id_for_each_sign_in(dji, account_file):
    account_file.parent.mkdir()
    account_file.write_text('{"device_id": "old"}')
    outgoing.choose(outgoing.DEFAULTS | {"new_device_id": True})
    seen = dji()
    for _ in range(2):
        account.sign_in("a@example.com", "x")
        assert "device_id" not in json.loads(account_file.read_text())
    assert len({"old", *(headers["DeviceId-Mc"] for _, headers in seen)}) == 3


def test_new_device_id_stays_the_same_during_a_captcha(monkeypatch):
    outgoing.choose(outgoing.DEFAULTS | {"new_device_id": True})
    monkeypatch.setattr(login, "read_login_key", lambda service=None: KEY)
    used = []

    def sign_in(name, password, device_id, key, solved):
        used.append(device_id)
        if not solved:
            raise login.CaptchaNeeded(SITE_KEY)
        return "123"

    monkeypatch.setattr(login, "sign_in", sign_in)
    for _ in range(2):
        with pytest.raises(login.CaptchaNeeded):
            account.sign_in("a@example.com", "x")
        account.sign_in("a@example.com", "x", solved="solved")
    assert used[0] == used[1] != used[2] == used[3]


def test_chinese_phone_numbers(dji):
    seen = dji()
    account.sign_in("13800138000", "x")
    assert seen[0][0]["areaCode"] == ["86"]


@pytest.mark.parametrize("code, message", [
    (515, "wrong email"), (604, "captcha"), (605, "captcha"), (521, "locked"), (999, "code 999"),
])
def test_refusals(dji, code, message):
    dji(json.dumps({"code": code, "data": None}).encode())
    with pytest.raises(LoginError, match=message):
        account.sign_in("a@example.com", "hunter2")
    assert account.saved_user_id() is None


def captcha_config(first, switch=False):
    return {"captchaConfig": {"AppLogin": {"captchaSwitch": switch, "captchaList": first}}}


@pytest.mark.parametrize("code", [604, 605])
def test_captcha_after_a_sign_in(dji, code):
    seen = dji(json.dumps({"code": code}).encode(), init=captcha_config(GOOGLE))
    with pytest.raises(login.CaptchaNeeded) as raised:
        account.sign_in("a@example.com", "hunter2")
    assert raised.value.site_key == SITE_KEY and len(seen) == 1
    assert account.saved_user_id() is None


def test_captcha_comes_before_the_password(dji):
    seen = dji(init=captcha_config(GOOGLE, switch=True))
    with pytest.raises(login.CaptchaNeeded):
        account.sign_in("a@example.com", "hunter2")
    assert seen == []


def test_solved_captcha(dji):
    seen = dji(init=captcha_config(GOOGLE, switch=True), ticket="the-ticket")
    account.sign_in("a@example.com", "hunter2", solved="solved")
    [(form, _)] = seen
    assert form["captchaTicket"] == ["the-ticket"] and form["password"] == ["hunter2"]
    assert account.saved_user_id() == "1234567890123456789"


@pytest.mark.parametrize("solved", ["wrong", "", "x" * 20000])
def test_refused_captcha_does_not_send_the_password(dji, solved):
    seen = dji()
    with pytest.raises(LoginError, match="captcha"):
        account.sign_in("a@example.com", "hunter2", solved=solved)
    assert seen == []


@pytest.mark.parametrize("first", [
    [], None, [{"captchaType": "imageCaptcha"}], [GOOGLE[0] | {"captchaType": "aliCaptchaV2"}],
    [{"captchaType": "googleCaptcha", "sdkConfig": {"google.siteKey": "<script>"}}],
    [{"captchaType": "googleCaptcha", "sdkConfig": {"google.siteKey": 5}}],
])
def test_other_captchas(dji, first):
    dji(b'{"code": 605}', init=captcha_config(first))
    with pytest.raises(LoginError, match="DJI Assistant 2"):
        account.sign_in("a@example.com", "hunter2")


@pytest.mark.parametrize("reply", [
    b"<html>", b"[]", b'{"code": 0}', b'{"code": [1]}', b'{"code": 0, "data": {"user_id": ""}}',
])
def test_unknown_replies(dji, reply):
    dji(reply)
    with pytest.raises(LoginError, match="unknown reply"):
        account.sign_in("a@example.com", "x")


def test_the_password_does_not_follow_a_redirect(serve, dji):
    other, requests = serve(lambda *args: (200, {}, ACCEPTED))
    seen = dji(b"", 307, {"Location": other})
    with pytest.raises(LoginError, match="HTTP 307"):
        account.sign_in("a@example.com", "x")
    assert len(seen) == 1 and requests == []


@pytest.mark.parametrize("name, password", [("", "x"), ("  ", "x"), ("a", ""), ("a" * 300, "x"), ("a", "x" * 300)])
def test_bad_input_sends_nothing(dji, name, password):
    seen = dji()
    with pytest.raises(LoginError):
        account.sign_in(name, password)
    assert seen == []


def test_a_failed_sign_in_keeps_the_old_account(dji):
    dji()
    account.sign_in("a@example.com", "x")
    dji(b'{"code": 515}')
    with pytest.raises(LoginError):
        account.sign_in("b@example.com", "x")
    assert account.saved_user_id() == "1234567890123456789"


@pytest.mark.parametrize("text", ["", "[]", '{"user_id": 5}', '{"user_id": ""}'])
def test_broken_saved_account(account_file, monkeypatch, text):
    account_file.parent.mkdir()
    account_file.write_text(text)
    monkeypatch.setattr(account, "read_user_id", lambda service: "777")
    assert account.current_user_id() == ("777", "assistant")
    account.sign_out()


@pytest.mark.parametrize("strings", [[], [KEY] * 3, [b"short"] * 4])
def test_other_assistant_version(monkeypatch, strings):
    monkeypatch.setattr(signing, "read_strings", lambda *args: strings)
    with pytest.raises(signing.SigningError, match="not supported"):
        login.read_login_key("DJIService")


def test_commands(dji, monkeypatch, capsys):
    dji()
    monkeypatch.setattr("builtins.input", lambda text: "a@example.com")
    monkeypatch.setattr(cli.getpass, "getpass", lambda text: "hunter2")
    assert cli.main(["sign-in"]) == 0
    assert cli.main(["sign-out"]) == 0
    out = capsys.readouterr().out
    assert not any(value in out for value in ("hunter2", TOKEN, "1234567890123456789"))
    assert account.saved_user_id() is None


def test_no_account_anywhere(monkeypatch, tmp_path):
    monkeypatch.setattr(account, "SETTINGS", str(tmp_path / "missing"))
    with pytest.raises(AccountError, match="sign in first"):
        account.current_user_id()


def test_choosing_between_accounts(dji, monkeypatch):
    monkeypatch.setattr(account, "read_user_id", lambda service: "777")
    dji()
    account.sign_in("a@example.com", "x")
    assert account.available() == ["app", "assistant"]
    account.use("assistant")
    assert account.current_user_id() == ("777", "assistant")
    account.use("app")
    assert account.current_user_id() == ("1234567890123456789", "app")
    account.use("assistant")
    account.sign_in("a@example.com", "x")
    assert account.current_user_id()[1] == "app"


def test_a_chosen_account_is_never_replaced(dji, monkeypatch):
    monkeypatch.setattr(account, "read_user_id", lambda service: "777")
    dji()
    account.sign_in("a@example.com", "x")
    account.use("assistant")

    def signed_out(service):
        raise AccountError("not signed in")

    monkeypatch.setattr(account, "read_user_id", signed_out)
    with pytest.raises(AccountError):
        account.current_user_id()
    assert account.available() == ["app"]
    with pytest.raises(AccountError, match="not signed in"):
        account.use("assistant")
    account.use("app")
    assert account.current_user_id()[1] == "app"
