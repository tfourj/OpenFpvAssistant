"""Sends all web requests of the app, so that choices about them count everywhere."""

import re
import urllib.request

# Chrome's on a Mac, as sign in names a Mac on every system. Chrome only ever changes the first number.
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/160.0.0.0 Safari/537.36"
)
MAX_USER_AGENT = 256
# Python can only use HTTP proxies. They can carry HTTPS without reading it.
PROXY = re.compile(r"(?:http://)?([A-Za-z0-9._-]{1,253}|\[[0-9A-Fa-f:.]{2,45}\]):(\d{1,5})/?", re.ASCII)
DEFAULTS = {"user_agent": None, "proxy": None, "new_device_id": False}

_chosen = dict(DEFAULTS)


class RequestError(Exception):
    pass


def choose(values):
    """Use these choices for all requests from now on."""
    global _chosen
    _chosen = {name: values[name] for name in DEFAULTS}


def chosen():
    return dict(_chosen)


def check_user_agent(text):
    """Return the user agent to send, or None for the default."""
    text = text.strip()
    if len(text) > MAX_USER_AGENT or not all(" " <= c <= "~" for c in text):
        raise RequestError(f"use up to {MAX_USER_AGENT} English letters, numbers and symbols")
    return text or None


def check_proxy(text):
    """Return the proxy's address, or None for no proxy."""
    text = text.strip()
    if not text:
        return None
    match = PROXY.fullmatch(text)
    if not match or not 0 < int(match[2]) < 65536:
        raise RequestError("enter an HTTP proxy without a password, such as 127.0.0.1:8080")
    return f"http://{match[1]}:{int(match[2])}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class _ChosenProxy(urllib.request.ProxyHandler):
    """Python's own one skips the proxy for addresses the system leaves out, which would show the IP address."""

    def __init__(self, address):
        super().__init__({"http": address, "https": address})
        self._host = address.removeprefix("http://")

    def proxy_open(self, request, proxy, kind):
        request.set_proxy(self._host, "http")


def open_request(request, timeout, redirects=True, system_proxy=True, chosen_proxy=True):
    """Send a request, or only an address, and return the reply."""
    if isinstance(request, str):
        request = urllib.request.Request(request)
    if _chosen["user_agent"] or not request.has_header("User-agent"):
        request.add_header("User-Agent", _chosen["user_agent"] or USER_AGENT)
    handlers = [] if redirects else [_NoRedirect]
    if chosen_proxy and _chosen["proxy"]:
        handlers.append(_ChosenProxy(_chosen["proxy"]))
    elif not system_proxy:
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers).open(request, timeout=timeout)
