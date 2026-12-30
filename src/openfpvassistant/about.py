"""Says which version and commit is running."""

import os
import re
import subprocess

from . import __version__

FOLDER = os.path.dirname(os.path.abspath(__file__))
# Written into packaged apps, which have no git folder.
FILE = os.path.join(FOLDER, "commit.txt")
# Only in apps that GitHub Actions built without a version tag.
TEST_FILE = os.path.join(FOLDER, "test-build.txt")


def _git(*args):
    command = ["git", "-C", FOLDER, *args]
    return subprocess.run(command, capture_output=True, text=True, timeout=5, check=True).stdout.strip()


def commit():
    """Return the short commit, or None if it is not known."""
    try:
        if os.path.exists(FILE):
            with open(FILE, encoding="ascii") as f:
                found = f.read().strip()
        # An installed copy can lie in the git folder of another project.
        elif _git("ls-files", "about.py"):
            found = _git("rev-parse", "HEAD")
        else:
            return None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return found[:7] if re.fullmatch("[0-9a-f]{7,64}", found) else None


def is_test():
    return os.path.exists(TEST_FILE)


def label():
    return " · ".join(filter(None, (f"v{__version__}", commit(), "test build" if is_test() else None)))
