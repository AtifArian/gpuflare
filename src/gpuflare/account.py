"""Who is signed in to Modal. gpuflare never reads, shows or stores the token itself."""
from __future__ import annotations

import subprocess
import sys

from . import doctor

_login: subprocess.Popen | None = None


def _run(*args: str, timeout: int = 15) -> str:
    try:
        r = subprocess.run([sys.executable, "-m", "modal", *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def workspace() -> str | None:
    return _run("profile", "current") or None


def info() -> dict:
    signed_in = doctor.has_token()
    return {"signed_in": signed_in, "workspace": workspace() if signed_in else None,
            "login_running": _login is not None and _login.poll() is None}


def start_login() -> dict:
    """Open Modal's own browser sign-in (`modal token new`). The user approves it in the browser."""
    global _login
    if _login is None or _login.poll() is not None:
        _login = subprocess.Popen([sys.executable, "-m", "modal", "token", "new"], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"login_running": True}
