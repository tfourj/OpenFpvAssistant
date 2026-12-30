"""Clicks through the Windows installer on GitHub and takes pictures of it: click_setup.py install|update"""

import ctypes
import sys
import time

from PIL import ImageGrab

GET_CHECK, CLICK = 0xF0, 0xF5
user = ctypes.windll.user32
Callback = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
user.EnumWindows.argtypes = [Callback, ctypes.c_void_p]
user.EnumChildWindows.argtypes = [ctypes.c_void_p, Callback, ctypes.c_void_p]
user.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
user.IsWindowVisible.argtypes = [ctypes.c_void_p]
user.SendMessageW.argtypes = user.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]


def windows(parent=None):
    """Return the visible windows, or controls of a window, as (text, handle)."""
    found = []

    def add(handle, _):
        text = ctypes.create_unicode_buffer(256)
        user.GetWindowTextW(handle, text, 256)
        if user.IsWindowVisible(handle):
            found.append((text.value.replace("&", ""), handle))
        return 1

    if parent is None:
        user.EnumWindows(Callback(add), None)
    else:
        user.EnumChildWindows(parent, Callback(add), None)
    return found


def find(name, seconds=60):
    """Wait for a control of the installer."""
    seen = []
    for _ in range(seconds * 5):
        seen = [control for title, window in windows() if title.startswith("Setup") for control in windows(window)]
        for text, handle in seen:
            if text == name:
                return handle
        time.sleep(0.2)
    ImageGrab.grab().save("setup-problem.png")
    sys.exit(f"no {name!r} in the installer, only {[text for text, _ in seen]}")


def is_checked(name):
    return user.SendMessageW(find(name), GET_CHECK, None, None) == 1


mode = sys.argv[1]
if mode == "update":
    # The app is open, and the installer asks to close it.
    button = find("OK")
    ImageGrab.grab().save("setup-close.png")
    user.PostMessageW(button, CLICK, None, None)
install = find("Install")
# It must not start on its own.
time.sleep(3)
if find("Install") != install:
    sys.exit("the installer went on without a click")
ImageGrab.grab().save(f"setup-{mode}-start.png")
user.PostMessageW(install, CLICK, None, None)
finish = find("Finish")
time.sleep(1)
ImageGrab.grab().save(f"setup-{mode}-end.png")
checked = is_checked("Create a desktop shortcut"), is_checked("Start OpenFpvAssistant")
if checked != (mode == "install", True):
    sys.exit(f"the boxes are {checked}")
if mode == "update":
    user.SendMessageW(find("Start OpenFpvAssistant"), CLICK, None, None)
user.PostMessageW(finish, CLICK, None, None)
