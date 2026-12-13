"""Local run registry so status/logs/cancel/pull work after the CLI exits."""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

from .errors import GpuflareError

FINAL = ("done", "failed", "cancelled", "capped")
LOCK = threading.RLock()  # the API's worker threads and request threads share runs.json; hold this for read-modify-write


def home() -> Path:
    """Where runs, settings and history live: one place per user, whichever folder gpuflare is started from.
    A .gpuflare folder already sitting here (how early builds worked) still wins."""
    if env := os.environ.get("GPUFLARE_HOME"):
        return Path(env)
    local = Path(".gpuflare")
    return local if local.is_dir() else Path.home() / ".gpuflare"


def under_home(folder: str) -> str:
    """A download folder given as a bare name sits next to home(), not wherever the server happened to start."""
    path = Path(folder).expanduser()
    return str(path if path.is_absolute() else home().parent / path)


def _file() -> Path:
    return home() / "runs.json"


def _all() -> list[dict]:
    f = _file()
    with LOCK:                                  # never read while another thread is saving
        runs = json.loads(f.read_text()) if f.exists() else []
    for r in runs:  # runs saved by v0.1 dev builds have no id/state
        r.setdefault("id", (r.get("app_id") or uuid.uuid4().hex)[-8:])
        r.setdefault("state", "running")
    return runs


def _save(runs: list[dict]) -> None:
    write_whole(_file(), json.dumps(runs, indent=2))


def write_whole(f: Path, text: str) -> None:
    """Replace a file in one step, so another process (the CLI beside the dashboard) never sees half of it."""
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(20):
        try:
            os.replace(tmp, f)
            return
        except PermissionError:                 # Windows: someone has the old file open for a moment
            if attempt == 19:
                raise
            time.sleep(0.02)


def add(app_name: str, call_ids: list[str], volume: str, gpu: str, count: int, **extra) -> dict:
    run = {"id": uuid.uuid4().hex[:8], "state": "running", "app": app_name, "calls": call_ids,
           "volume": volume, "gpu": gpu, "count": count, "started": time.time(), "error": None, **extra}
    with LOCK:
        _save(_all() + [run])
    return run


def list_runs() -> list[dict]:
    return list(reversed(_all()))  # newest first


def get(run_id: str | None = None) -> dict:
    runs = _all()
    if run_id is None:
        if not runs:
            raise GpuflareError("no_runs", "No runs yet. Start one with: gpuflare run job.toml")
        return runs[-1]
    for r in runs:
        if r["id"] == run_id:
            return r
    raise GpuflareError("unknown_run", f"No run with id {run_id!r}. See: gpuflare runs")


def update(run_id: str, **fields) -> dict:
    with LOCK:
        runs = _all()
        for r in runs:
            if r["id"] == run_id:
                r.update(fields)
                _save(runs)
                return r
    raise GpuflareError("unknown_run", f"No run with id {run_id!r}.")


def latest() -> dict | None:  # kept for callers that want "no runs" without an exception
    runs = _all()
    return runs[-1] if runs else None
