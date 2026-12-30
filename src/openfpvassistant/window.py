"""Shows the app in its own window, using the web view that comes with the system."""

import threading

BACKGROUND = "#17191c"


class WindowError(Exception):
    pass


def show(server, url, busy):
    """Serve the page to a window until it is closed. busy() tells whether closing has to wait."""
    try:
        import webview
    except ImportError as e:
        raise WindowError(f"the window library is missing: {e}")
    window = webview.create_window(
        "OpenFpvAssistant", url, width=1100, height=800, min_size=(480, 480),
        background_color=BACKGROUND, text_select=True,
    )
    # Returning False keeps the window open.
    window.events.closing += lambda: not busy()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        webview.start()
    except webview.errors.WebViewException as e:
        raise WindowError(f"no window could be opened: {e}")
    finally:
        server.shutdown()
        thread.join()
