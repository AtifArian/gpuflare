"""Turns a Job into Modal calls. Needs a Modal login; the logic that doesn't lives in plan/preflight/state."""
from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Iterator

import modal
import modal.exception as mexc

from . import notebook, plan, preflight, remote, state
from .errors import GpuflareError
from .job import Job
from .plan import COST_INCLUDES, PRICES, RETRIES, job_name, rate  # noqa: F401  (re-exported)

VOLUME = "gpuflare-files"


def image(job: Job) -> modal.Image:
    if job.mode == "blender":
        img = (modal.Image.debian_slim(python_version="3.11")
               .apt_install("wget", "xz-utils", "libx11-6", "libxi6", "libxxf86vm1", "libxfixes3",
                            "libxrender1", "libgl1", "libxkbcommon0", "libsm6", "libegl1")
               .run_commands(f"wget -q {plan.blender_url(job)} -O /tmp/blender.tar.xz",
                             "mkdir -p /opt/blender && tar -xf /tmp/blender.tar.xz -C /opt/blender --strip-components=1",
                             "rm /tmp/blender.tar.xz"))
    else:
        img = modal.Image.debian_slim(python_version="3.11")
        if job.requirements:
            img = img.pip_install_from_requirements(job.requirements)
    return img.env({"GPUFLARE_VOLUME": VOLUME}).add_local_python_source("gpuflare")


def upload(job: Job) -> str:
    """Put inputs on the volume; data/ is re-sent only when its hash changed."""
    name = job_name(job)
    vol = modal.Volume.from_name(VOLUME, create_if_missing=True, version=2)
    entry = Path(job.entry)
    tmp = Path(tempfile.mkdtemp())
    if entry.suffix == ".ipynb":
        code, skipped = notebook.ipynb_to_py(entry)
        if skipped:
            print(f"note: commented out {skipped} notebook magic/shell lines")
        entry = tmp / (entry.stem + ".py")
        entry.write_text(code, encoding="utf-8")
    data_hash = ""
    if job.data:
        h = hashlib.sha256()
        for f in sorted(Path(job.data).rglob("*")):
            if f.is_file():
                h.update(f.relative_to(job.data).as_posix().encode())
                h.update(str(f.stat().st_size).encode() + str(int(f.stat().st_mtime)).encode())
        data_hash = h.hexdigest()
    old = b""
    try:
        old = b"".join(vol.read_file(f"{name}/.data_hash"))
    except Exception:
        pass
    with vol.batch_upload(force=True) as b:
        b.put_file(str(entry), f"{name}/in/{entry.name}")
        if job.requirements:
            b.put_file(job.requirements, f"{name}/in/requirements.txt")
        if job.data and old.decode() != data_hash:
            print("uploading data folder...")
            b.put_directory(job.data, f"{name}/data")
            (tmp / "h").write_text(data_hash)
            b.put_file(str(tmp / "h"), f"{name}/.data_hash")
    return entry.name


def launch(job: Job) -> dict:
    """Run the free preflight, upload, and start the containers. Returns the stored run record."""
    pf = preflight.preflight(job)
    if not pf["ok"]:
        raise GpuflareError("preflight", "; ".join(pf["errors"]))
    name = job_name(job)
    entry = upload(job)
    ranges = plan.frame_ranges(job)
    timeout = plan.cap_seconds(job, len(ranges))
    vol = modal.Volume.from_name(VOLUME, create_if_missing=True, version=2)
    app = modal.App(f"gpuflare-{name}")
    kw = dict(image=image(job), volumes={remote.ROOT: vol}, timeout=timeout,
              retries=modal.Retries(max_retries=RETRIES, initial_delay=5.0), single_use_containers=True)
    if job.mode == "blender":
        fn = app.function(gpu=job.gpu, **kw)(remote.render_chunk)
        args = [(name, entry, s, e, job.device) for s, e in ranges]
    else:
        fn = app.function(gpu=job.gpu, **kw)(remote.run_script)
        args = [(name, entry)]
    with modal.enable_output(), app.run(detach=True):
        calls = [fn.spawn(*a) for a in args]
        app_id = app.app_id
    return state.add(app.name, [c.object_id for c in calls], VOLUME, job.gpu, len(calls),
                     app_id=app_id, job=name, timeout=timeout, mode=job.mode, max_cost=job.max_cost,
                     start=job.frame_start, end=job.frame_end, fps=job.fps)


def derive_state(done: int, failed: int, capped: int, running: int, current: str) -> str:
    """Overall run state from container counts. A cancelled run stays cancelled."""
    if current == "cancelled":
        return "cancelled"
    if running:
        return "running"
    if capped:
        return "capped"       # Modal killed a container at the spend-cap timeout
    return "failed" if failed else "done"


def frame_progress(run: dict) -> dict | None:
    """Frames present on the volume (Blender runs). Counts file names only, never reads partial files."""
    if run.get("mode") != "blender" or "end" not in run or "start" not in run:  # old records lack the range
        return None
    total = run["end"] - run["start"] + 1
    try:
        vol = modal.Volume.from_name(run["volume"], version=2)
        names = {Path(e.path).name for e in vol.listdir(f"{run['job']}/frames")}
    except Exception:
        return {"done": None, "total": total}
    done = sum(1 for n in range(run["start"], run["end"] + 1) if f"frame_{n:04d}.png" in names)
    return {"done": done, "total": total}


def status(run: dict) -> dict:
    done = failed = capped = 0
    for cid in run["calls"]:
        try:
            modal.FunctionCall.from_id(cid).get(timeout=0)
            done += 1
        except mexc.FunctionTimeoutError:       # order matters: both of these subclass TimeoutError
            capped += 1
        except mexc.OutputExpiredError:
            done += 1                           # old result expired after finishing
        except TimeoutError:
            pass                                # not ready yet = still running
        except Exception:
            failed += 1
    total = len(run["calls"])
    running = total - done - failed - capped
    st = derive_state(done, failed, capped, running, run.get("state", "running"))
    if st == "cancelled":
        failed, running = failed + running, 0   # cancel takes a moment to reach Modal; don't show phantom runners
    if st != run.get("state"):
        state.update(run["id"], state=st, finished=time.time() if st != "running" else None)
    elapsed = time.time() - run["started"]
    cost = min(elapsed, run.get("timeout", elapsed)) * running * rate(run["gpu"])
    return {"state": st,
            "containers": {"total": total, "done": done, "running": running, "failed": failed + capped},
            "frames": frame_progress(run),
            "elapsed_s": elapsed, "cost_so_far": cost, "cost_includes": COST_INCLUDES}


def cancel(run: dict) -> str:
    """Cancel containers that are still running. Returns the run's final state; a run that
    already finished keeps its real state instead of being relabelled 'cancelled'."""
    st = status(run)["state"]
    if st != "running":
        return st
    for cid in run["calls"]:
        modal.FunctionCall.from_id(cid).cancel()
    state.update(run["id"], state="cancelled")
    return "cancelled"


def log_lines(run: dict) -> Iterator[str]:
    """Yield log lines of the run's app as they arrive; ends when the app stops."""
    p = subprocess.Popen([sys.executable, "-m", "modal", "app", "logs", run["app_id"]],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    try:
        for line in p.stdout:
            yield line.rstrip("\r\n")
    finally:
        p.terminate()


def pull(run: dict, dest: str) -> None:
    sub = run["job"] + ("/frames" if run["mode"] == "blender" else "/results")
    Path(dest).mkdir(parents=True, exist_ok=True)
    r = subprocess.run([sys.executable, "-m", "modal", "volume", "get", "--force", run["volume"], sub, dest])
    if r.returncode:
        raise GpuflareError("pull_failed", f"Download failed (modal volume get exited {r.returncode}).")
