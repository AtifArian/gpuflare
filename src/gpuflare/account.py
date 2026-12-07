"""Who is signed in to Modal. gpuflare never shows or stores the token; everything here runs Modal's own CLI.

There is no sign-out: Modal's CLI has none. Tokens are deleted at https://modal.com/settings/tokens.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading

from modal.config import config_profiles

from . import doctor, state
from .errors import GpuflareError

_login: subprocess.Popen | None = None
_prompt: dict = {}          # the link (and code, if any) Modal printed for the sign-in now in progress


def _env() -> dict:
    return {**os.environ, "PYTHONIOENCODING": "utf-8"}      # Modal prints symbols that Windows' default can't


def _cli(*args: str) -> str | None:
    """Output of `modal <args>`, or None if it failed."""
    try:
        r = subprocess.run([sys.executable, "-m", "modal", *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=15, env=_env())
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def profiles() -> list[dict]:
    """`modal profile list`: one entry per account signed in on this computer."""
    try:
        return json.loads(_cli("profile", "list", "--json") or "[]")
    except ValueError:
        return []


def info() -> dict:
    saved = doctor.has_token()
    # a MODAL_TOKEN_ID variable beats the saved accounts, so listing or switching them would only mislead
    # nothing saved at all (a first-time user): answer at once instead of asking Modal's CLI
    found = profiles() if (saved or config_profiles()) and not os.environ.get("MODAL_TOKEN_ID") else []
    active = next((p for p in found if p.get("active")), None)
    # Modal's label for a token that was deleted or expired (offline and timeouts are labelled differently)
    expired = saved and bool(active) and active.get("workspace") == "Unknown (authentication failure)"
    name = None
    if saved and active and not expired:
        ws = active.get("workspace") or ""
        name = active["name"] if not ws or ws.startswith("Unknown") else ws
    code = _login.poll() if _login else None
    running = _login is not None and code is None
    return {"signed_in": saved and not expired, "expired": expired, "workspace": name, "profiles": found,
            "login_running": running, "login_failed": bool(code),
            "login_url": _prompt.get("url") if running else None, "login_code": _prompt.get("code") if running else None}


def switch(name: str) -> dict:
    """`modal profile activate <name>`."""
    if any(r["state"] in ("uploading", "running") for r in state.list_runs()):
        # the other account can't see that run, so Stop would no longer reach it
        raise GpuflareError("run_active", "A job is still running. Wait for it or stop it, then switch account.")
    if name not in [p["name"] for p in profiles()]:
        raise GpuflareError("unknown_profile", f"No Modal account called {name} on this computer.")
    if _cli("profile", "activate", name) is None:
        raise GpuflareError("switch_failed", f"Modal could not switch. Try: modal profile activate {name}")
    return info()


def _watch(lines) -> None:
    """Keep what Modal prints, so the dashboard can show it when no browser opens. Reads to the end."""
    for line in lines:
        if line.strip().startswith("https://"):
            _prompt["url"] = line.strip()
        elif m := re.search(r"Enter this code:\s*(\S+)", line):
            _prompt["code"] = m[1]


def start_login() -> dict:
    """Open Modal's own browser sign-in (`modal token new`). The user approves it in the browser."""
    global _login
    if _login is None or _login.poll() is not None:
        # adding a second account must not switch to it: only switch() does that, and it checks for running jobs
        keep = ["--no-activate"] if info()["signed_in"] else []
        _prompt.clear()
        _login = subprocess.Popen([sys.executable, "-m", "modal", "token", "new", *keep], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                  encoding="utf-8", errors="replace",
                                  # unbuffered, or the link only arrives when the process ends; wide, so it isn't wrapped
                                  env={**_env(), "PYTHONUNBUFFERED": "1", "COLUMNS": "1000"})
        threading.Thread(target=_watch, args=(_login.stdout,), daemon=True).start()
    return {"login_running": True}


def stop_login_process() -> None:
    global _login
    if _login is not None and _login.poll() is None:
        _login.terminate()
    _login = None
    _prompt.clear()


def cancel_login() -> dict:
    """Stop waiting for the browser (a closed tab would otherwise leave it waiting for ever)."""
    stop_login_process()
    return info()
