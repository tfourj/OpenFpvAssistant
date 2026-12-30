"""Checks on Windows that the way the installer closes the app does not cut off an update: check_close.py"""

import os
import subprocess
import sys
import tempfile
import threading
import time

from openfpvassistant import window
from openfpvassistant.server import App, make_server

busy = True


def ask_to_close():
    subprocess.run(["taskkill", "/PID", str(os.getpid())], check=False)


def check():
    global busy
    time.sleep(8)
    ask_to_close()
    time.sleep(5)
    if ended.is_set():
        return
    print("stayed open while busy", flush=True)
    busy = False
    ask_to_close()
    if not ended.wait(15):
        print("did not close", file=sys.stderr, flush=True)
        os._exit(1)


ended = threading.Event()
with tempfile.TemporaryDirectory() as folder:
    server, url = make_server(App(folder, demo=True))
    threading.Thread(target=check, daemon=True).start()
    window.show(server, url, lambda: busy)
    ended.set()
    server.server_close()
if busy:
    sys.exit("the window closed while it was busy")
print("closed when it was done")
