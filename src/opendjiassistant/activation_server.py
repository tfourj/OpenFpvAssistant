"""Posts an activation request. For now it only accepts a server on this computer."""

import http.client
import urllib.error
import urllib.parse
import urllib.request

from .activation import ActivationError

PATH = "/api/v3/eagle/activation"
MAX_REPLY = 1024 * 1024
TIMEOUT = 30.0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class ActivationServer:
    def __init__(self, address, key):
        parts = urllib.parse.urlsplit(address)
        # DJI's server stays locked out until activation is allowed on real goggles.
        if parts.scheme != "http" or parts.hostname != "127.0.0.1":
            raise ValueError("activation requests can only go to a server on this computer")
        self.key = key
        self._url = f"http://127.0.0.1:{parts.port or 80}{PATH}"
        # Without a proxy or redirects, the request cannot end up anywhere else.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)

    def post(self, body, headers):
        """Send the request once. It is never repeated, since the first one may have counted."""
        request = urllib.request.Request(self._url, data=body, headers=headers, method="POST")
        try:
            with self._opener.open(request, timeout=TIMEOUT) as response:
                raw = response.read(MAX_REPLY + 1)
        except urllib.error.HTTPError as e:
            e.close()
            raise ActivationError(2, f"HTTP {e.code}")
        except (OSError, http.client.HTTPException) as e:
            raise ActivationError(2, str(e))
        if len(raw) > MAX_REPLY:
            raise ActivationError(2, "the reply is larger than expected")
        return raw
