"""Disk and cloud storage: what gpuflare keeps on your Modal volume and in the local preview cache."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import modal

from . import state
from .errors import GpuflareError

VOLUME = "gpuflare-files"
_FILE = 1
_SAFE = re.compile(r"[A-Za-z0-9_-]+")


def _vol():
    return modal.Volume.from_name(VOLUME, version=2)


def volume_report() -> dict:
    """One row per job folder on the volume, with size and whether its results were downloaded."""
    runs = state.list_runs()
    rows = []
    try:
        tops = _vol().listdir("/")
    except Exception as e:
        raise GpuflareError("volume_unavailable", f"Could not read the Modal volume: {e}") from e
    for e in tops:
        if e.type == _FILE:
            continue
        name = Path(e.path).name
        files = [x for x in _vol().listdir(name, recursive=True) if x.type == _FILE]
        mine = [r for r in runs if r.get("job") == name]
        rows.append({"job": name, "bytes": sum(x.size for x in files), "files": len(files),
                     "pulled": any(r.get("pulled_to") for r in mine),
                     "active": any(r["state"] in ("running", "uploading") for r in mine),
                     "last_run": mine[0]["id"] if mine else None})
    rows.sort(key=lambda r: -r["bytes"])
    return {"volume": VOLUME, "bytes": sum(r["bytes"] for r in rows), "jobs": rows}


def delete_job(job: str) -> None:
    """Remove a job's inputs, frames and results from the volume. Refuses while a run of it is active."""
    if not _SAFE.fullmatch(job):
        raise GpuflareError("invalid_job", "Not a valid job folder name.")
    if any((r.get("job") == job or (job == "_kaggle" and r.get("mode") == "script"))
           and r["state"] in ("running", "uploading") for r in state.list_runs()):
        raise GpuflareError("run_active", "A run of this job is still going. Stop it first.")
    try:
        _vol().remove_file(job, recursive=True)
    except Exception as e:
        raise GpuflareError("delete_failed", f"Could not delete {job}: {e}") from e


def cache_dir() -> Path:
    return state._file().parent / "cache"


def cache_info() -> dict:
    d = cache_dir()
    files = [p for p in d.rglob("*") if p.is_file()] if d.exists() else []
    return {"path": str(d), "bytes": sum(p.stat().st_size for p in files), "files": len(files)}


def cache_clear() -> None:
    shutil.rmtree(cache_dir(), ignore_errors=True)
