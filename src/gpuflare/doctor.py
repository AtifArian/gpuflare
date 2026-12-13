"""Setup checks. Never prints, copies or stores the Modal token."""
from __future__ import annotations

import json
import os
import platform
import shutil
import sys
import time
import urllib.request
from pathlib import Path

import modal

from . import __version__, state

# pipx keeps gpuflare in its own environment, where a plain pip install would not reach
UPDATE_COMMAND = ("pipx runpip gpuflare install -U modal" if (Path(sys.prefix) / "pipx_metadata.json").is_file()
                  else "python -m pip install -U modal")


def _config_stamp() -> tuple[int, int] | None:
    try:
        from modal.config import user_config_path
        s = os.stat(user_config_path)
        return s.st_mtime_ns, s.st_size          # size too: Modal empties the file before rewriting it
    except OSError:
        return None


_stamp = _config_stamp()


def sync_login() -> None:
    """Modal reads ~/.modal.toml once per process. Re-read it after a sign-in or account switch."""
    global _stamp
    now = _config_stamp()
    if now == _stamp:
        return
    try:
        # ponytail: private Modal internals (checked on 1.7.0); if they move, restarting gpuflare does the same job
        from modal import config as mc
        from modal.client import _Client
        mc._user_config = mc._read_user_config()
        mc._profile = os.environ.get("MODAL_PROFILE") or mc._config_active_profile()
        _Client._client_from_env = None
    except Exception:
        return                      # e.g. the file is half written: try again on the next call
    _stamp = now


def has_token() -> bool:
    sync_login()
    try:
        from modal.config import config
        return bool(config.get("token_id"))
    except Exception:
        return False


def check(online: bool = True) -> list[tuple[bool, str]]:
    """Quick setup check used by the CLI."""
    res = []
    has = has_token()
    res.append((has, "Modal token found" if has else "No Modal token. Run: gpuflare login"))
    if has and online:
        try:
            modal.Volume.from_name("gpuflare-files", create_if_missing=True, version=2).hydrate()
            res.append((True, "Modal reachable, volume 'gpuflare-files' ready"))
        except Exception as e:
            res.append((False, f"Modal call failed: {e}"))
    return res


def _ver(s: str) -> tuple:
    return tuple(int(p) for p in s.split(".") if p.isdigit())


def _latest_modal() -> str | None:
    try:
        with urllib.request.urlopen("https://pypi.org/pypi/modal/json", timeout=4) as r:
            return json.load(r)["info"]["version"]
    except Exception:
        return None


def _item(group: str, id_: str, name: str, detail: str, state: str, action: dict | None = None) -> dict:
    return {"group": group, "id": id_, "name": name, "detail": detail, "state": state, "action": action}


def report(output_folder: str = "") -> dict:
    """Grouped checks for the Doctor page. state: ok | warn | fail | info."""
    import importlib.metadata as md
    from . import account, preflight
    items = []
    # --- Modal
    try:
        installed = md.version("modal")
    except Exception:
        installed = None
    latest = _latest_modal()
    if installed and latest and _ver(latest) > _ver(installed):
        items.append(_item("Modal", "client", "Modal client installed",
                           f"modal {installed} is installed. Version {latest} is available.", "warn",
                           {"label": "Copy update command", "kind": "copy", "value": UPDATE_COMMAND}))
    elif installed:
        items.append(_item("Modal", "client", "Modal client installed",
                           f"modal {installed}" + (", up to date" if latest else " (could not check for updates)"), "ok"))
    else:
        items.append(_item("Modal", "client", "Modal client installed", "modal is not installed.", "fail",
                           {"label": "Copy install command", "kind": "copy", "value": "python -m pip install modal"}))
    who = account.info()
    if not who["signed_in"]:
        items.append(_item("Modal", "token", "Signed in to Modal",
                           "Your saved Modal token no longer works." if who["expired"] else "No Modal token found.", "fail",
                           {"label": "Sign in", "kind": "login", "value": ""}))
    else:
        ws = who["workspace"]
        items.append(_item("Modal", "token", "Signed in to Modal", f"Workspace {ws}" if ws else "Token found", "ok"))
        try:
            modal.Volume.from_name("gpuflare-files", create_if_missing=True, version=2).hydrate()
            items.append(_item("Modal", "reach", "Modal reachable", "Volume 'gpuflare-files' is ready.", "ok"))
        except Exception as e:
            items.append(_item("Modal", "reach", "Modal reachable", f"Modal call failed: {e}", "fail"))
    # --- this computer
    target = Path(state.under_home(output_folder or "gpuflare-out")).resolve()
    probe = target
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        free = shutil.disk_usage(probe).free
        test = probe / ".gpuflare-write-test"
        test.write_text("x")
        test.unlink()
        items.append(_item("This computer", "output", "Output folder writable",
                           f"{target} has {free / 1e9:.1f} GB free, about {int(free / 2.2e6):,} 1080p PNG frames", "ok"))
    except OSError as e:
        items.append(_item("This computer", "output", "Output folder writable", f"Cannot write to {target}: {e}", "fail"))
    ff = shutil.which("ffmpeg")
    items.append(_item("This computer", "ffmpeg", "ffmpeg", ff or "Not found. Only needed to join frames into a video on this computer.",
                       "ok" if ff else "info"))
    bl = preflight.find_blender()
    items.append(_item("This computer", "blender", "Blender on this computer",
                       f"Found {bl}. Used to check scenes before upload." if bl else
                       "Not found. Not required; scenes are then not checked for unpacked textures before upload.",
                       "ok" if bl else "info"))
    items.append(_item("gpuflare", "version", "gpuflare", f"gpuflare {__version__}, Python {platform.python_version()} "
                       f"on {platform.system()}", "info"))
    return {"checks": items, "checked_at": time.time(),
            "ok": sum(1 for i in items if i["state"] in ("ok", "info")),
            "warn": sum(1 for i in items if i["state"] in ("warn", "fail")), "total": len(items),
            "note": "Modal's free Starter plan includes $30 of compute per month. Add a payment method in your Modal "
                    "workspace billing settings to run GPU jobs, and set a spending limit there too."}
