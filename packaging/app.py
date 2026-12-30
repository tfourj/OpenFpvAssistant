"""Starts the packaged app."""

import os
import sys

import certifi

# The Python inside has no certificates of its own on every system.
os.environ.setdefault("SSL_CERT_FILE", certifi.where())

from openfpvassistant.cli import main  # noqa: E402

if sys.platform == "win32":
    import ctypes

    # Tells the installer that the app is running. Windows removes it when the app ends.
    ctypes.windll.kernel32.CreateMutexW(None, False, "OpenFpvAssistant")

if __name__ == "__main__":
    sys.exit(main())
