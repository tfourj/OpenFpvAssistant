"""Looks for a newer version of this app on GitHub."""

import http.client
import json
import re
import urllib.error
import urllib.request

from . import __version__, log, outgoing

REPO = "tfourj/OpenFpvAssistant"
API = "https://api.github.com"
PAGE = f"https://github.com/{REPO}/releases"
# Like v1.0.0, or v1.0.0-rc1 for a beta.
TAG = re.compile(r"v(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-(alpha|beta|rc)\.?(\d{1,6}))?", re.ASCII)
MAX_REPLY = 8 * 1024 * 1024
TIMEOUT = 15


class ReleaseError(Exception):
    pass


def parse_tag(tag):
    """Return a key that sorts tags by age, or None. A finished version comes after its betas."""
    match = TAG.fullmatch(tag) if isinstance(tag, str) else None
    if match is None:
        return None
    *numbers, stage, count = match.groups()
    return (*map(int, numbers), stage or "stable", int(count or 0))


def is_beta(tag):
    key = parse_tag(tag)
    return key is not None and key[3] != "stable"


def find_newer(releases, beta=False, current=f"v{__version__}"):
    """Return the newest tag after the current one, or None."""
    known = parse_tag(current)
    tags = []
    for release in releases:
        tag = release.get("tag_name") if isinstance(release, dict) else None
        if parse_tag(tag) is None or release.get("draft"):
            continue
        if beta or not (is_beta(tag) or release.get("prerelease")):
            tags.append(tag)
    newest = max(tags, key=parse_tag, default=None)
    return newest if newest and (known is None or parse_tag(newest) > known) else None


def fetch(repo, timeout=TIMEOUT):
    """Ask GitHub for the releases. It only gets what every request has, such as the IP address."""
    path = f"/repos/{repo}/releases?per_page=100"
    log.add("web", f"GET {API}{path}")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "OpenFpvAssistant"}
    try:
        with outgoing.open_request(urllib.request.Request(API + path, headers=headers), timeout) as response:
            raw = response.read(MAX_REPLY + 1)
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 404:
            raise ReleaseError("no public releases were found on GitHub") from None
        raise ReleaseError(f"GitHub returned HTTP {e.code}") from None
    except (OSError, http.client.HTTPException) as e:
        raise ReleaseError(f"cannot reach GitHub: {e}") from None
    try:
        releases = json.loads(raw) if len(raw) <= MAX_REPLY else None
    except ValueError:
        releases = None
    if not isinstance(releases, list):
        raise ReleaseError("GitHub sent an unknown reply")
    return releases


def check(beta=False):
    return find_newer(fetch(REPO), beta)


def page(tag):
    """Return the address of a release. It is not taken from the reply."""
    if parse_tag(tag) is None:
        raise ReleaseError("the version is not valid")
    return f"{PAGE}/tag/{tag}"
