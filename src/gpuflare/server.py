"""`gpuflare serve`: run the local API, with or without the browser dashboard.

Contract (docs/api-plan.md section 6):
- token comes from the GPUFLARE_TOKEN environment variable, never argv;
- the socket is bound first (port 0 = any free port), then handed to uvicorn, so there is no port race;
- once the server accepts connections, ONE flushed JSON line goes to stdout: {"event":"ready","port":N,"version":V};
- everything else (uvicorn, Modal progress output) goes to stderr;
- the process exits when its stdin closes (parent died), unless stdin is a terminal.
"""
from __future__ import annotations

import json
import os
import secrets
import socket
import sys
import threading
import webbrowser

from . import __version__
from .errors import GpuflareError

TOKEN_ENV = "GPUFLARE_TOKEN"


def serve(host: str = "127.0.0.1", port: int = 0, allow_origins: list[str] | None = None,
          ui: bool = False, open_browser: bool = True) -> None:
    """ui=True: also serve the dashboard page at / and (unless open_browser is False) open it in the browser.
    The token then comes from GPUFLARE_TOKEN if set, else a fresh random one that only goes into the URL fragment."""
    try:
        import uvicorn
        from .api import create_app
    except ImportError as e:
        raise GpuflareError("ui_not_installed", "fastapi or uvicorn is missing. Reinstall gpuflare: pipx reinstall gpuflare") from e
    token = os.environ.get(TOKEN_ENV, "")
    if ui and not token:
        token = secrets.token_urlsafe(24)
    if len(token) < 16:
        raise GpuflareError("no_token", f"Set {TOKEN_ENV} to a random secret of at least 16 characters.")

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((host, port))
    bound = sock.getsockname()[1]
    origins = list(allow_origins or [])
    origins += [f"http://127.0.0.1:{bound}", f"http://localhost:{bound}"]   # the dashboard served by this process

    real_stdout = sys.stdout

    def ready():
        real_stdout.write(json.dumps({"event": "ready", "port": bound, "version": __version__}) + "\n")
        real_stdout.flush()
        sys.stdout = sys.stderr          # from here on, stray prints (Modal output) must not corrupt stdout
        if ui:
            url = f"http://127.0.0.1:{bound}/#token={token}"
            print(f"gpuflare dashboard: {url}\n(press Ctrl+C to stop)", file=sys.stderr, flush=True)
            if open_browser:
                webbrowser.open(url)

    app = create_app(token, origins, on_startup=ready, ui=ui)
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))

    if not ui and not sys.stdin.isatty():
        def watch_parent():
            try:
                sys.stdin.read()          # blocks until the parent closes the pipe
            finally:
                server.should_exit = True
        threading.Thread(target=watch_parent, daemon=True).start()

    server.run(sockets=[sock])
