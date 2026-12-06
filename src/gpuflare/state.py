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


def _file() -> Path:
    return Path(os.environ.get("GPUFLARE_HOME", ".gpuflare")) / "runs.json"


def _all() -> list[dict]:
    f = _file()
    runs = json.loads(f.read_text()) if f.exists() else []
    for r in runs:  # runs saved by v0.1 dev builds have no id/state
        r.setdefault("id", (r.get("app_id") or uuid.uuid4().hex)[-8:])
        r.setdefault("state", "running")
    return runs


def _save(runs: list[dict]) -> None:
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(runs, indent=2))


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
