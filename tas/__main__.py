"""Double-click entry point: starts the local server and opens the search page."""
from __future__ import annotations

import json
import multiprocessing
import socket
import sys
import time
import urllib.request
import webbrowser

PREFERRED_PORT = 48765


def _already_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=2) as r:
            return json.loads(r.read()).get("app") == "Twitch Archive Search"
    except Exception:
        return False


def _port_free(port: int) -> bool:
    with socket.socket() as s:
        if sys.platform != "win32":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # same as the server does
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def main(argv=None) -> int:
    sys.stdout.reconfigure(line_buffering=True) if hasattr(sys.stdout, "reconfigure") else None
    multiprocessing.freeze_support()
    from . import APP_NAME, chatsearch
    from .config import Config
    from .server import App, serve

    argv = sys.argv[1:] if argv is None else argv
    open_browser = "--no-browser" not in argv
    port = PREFERRED_PORT
    if _already_running(port):
        if open_browser:
            webbrowser.open(f"http://127.0.0.1:{port}/")
        print(f"{APP_NAME} is already running. Opened it in your browser.")
        return 0
    if not _port_free(port):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

    app = App(Config())
    httpd = serve(app, port)
    url = f"http://127.0.0.1:{port}/"
    print(f"{APP_NAME} is running at {url}")
    print(f"Your data is saved in: {app.config.data_dir}")
    print("Keep this window open while you use it. Close it, or press Quit on the page, to stop.")
    if open_browser:
        webbrowser.open(url)
    try:
        while not app.quit_event.wait(1):
            pass
    except KeyboardInterrupt:
        pass
    app.jobs.stop_all()
    httpd.shutdown()
    chatsearch.shutdown()
    time.sleep(0.2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
