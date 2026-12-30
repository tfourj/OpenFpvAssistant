"""Sends all web requests of the app, so that choices about them count everywhere."""

import urllib.request


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def open_request(request, timeout, redirects=True, system_proxy=True):
    """Send a request, or only an address, and return the reply."""
    if isinstance(request, str):
        request = urllib.request.Request(request)
    handlers = [] if redirects else [_NoRedirect]
    if not system_proxy:
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers).open(request, timeout=timeout)
