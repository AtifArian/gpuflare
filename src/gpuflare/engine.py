"""Turns a Job into Modal calls. Needs a Modal login; the logic that doesn't lives in plan/preflight/state."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, replace
from pathlib import Path
from typing import Callable

import modal
import modal.exception as mexc

from . import history, media, notebook, plan, preflight, projects, remote, state
from .errors import GpuflareError
from .job import Job
from .plan import COST_INCLUDES, PRICES, RETRIES, job_name, rate  # noqa: F401  (re-exported)

VOLUME = "gpuflare-files"
TEST_FRAMES = "frames-test"      # test renders write here so they never collide with real frames
TEST_MAX_COST = 0.5              # a 2-frame test must stay cheap whatever the job's own cap is
_FILE = 1                        # modal FileEntry.type value for a regular file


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
    original = Path(job.entry)
    entry = original
    tmp = Path(tempfile.mkdtemp())
    if entry.suffix == ".ipynb":
        code, skipped = notebook.ipynb_to_py(entry)
        if skipped:
            print(f"note: commented out {skipped} notebook magic/shell lines", file=sys.stderr)
        entry = tmp / (entry.stem + ".py")
        entry.write_text(code, encoding="utf-8")
    project = Path(job.project) if job.project else None
    if project:                                   # script path inside the uploaded folder, e.g. "sub/train.py"
        entry_rel = original.resolve().relative_to(project.resolve()).with_name(entry.name).as_posix()
    else:
        entry_rel = entry.name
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
        sent = set()
        if project:                               # the script's folder, minus .gitignore and junk
            for rel in projects.iter_files(project):
                if (project / rel).resolve() == original.resolve():
                    continue                      # the entry itself is sent below (converted if it was a notebook)
                b.put_file(str(project / rel), f"{name}/in/{rel.as_posix()}")
                sent.add(rel.as_posix())
        b.put_file(str(entry), f"{name}/in/{entry_rel}")
        if job.requirements and "requirements.txt" not in sent:
            b.put_file(job.requirements, f"{name}/in/requirements.txt")
        if job.data and old.decode() != data_hash:
            print("uploading data folder...", file=sys.stderr)
            b.put_directory(job.data, f"{name}/data")
            (tmp / "h").write_text(data_hash)
            b.put_file(str(tmp / "h"), f"{name}/.data_hash")
    return entry_rel


def begin(job: Job, kind: str = "run", **extra) -> dict:
    """Create the run record immediately (state 'uploading') so the UI has something to show and
    failures during upload have somewhere to land. Cheap: no Modal calls, no preflight."""
    try:
        job.validate()
    except ValueError as e:
        raise GpuflareError("invalid_job", str(e)) from e
    ranges = plan.frame_ranges(job)
    return state.add(f"gpuflare-{job_name(job)}", [], VOLUME, job.gpu, len(ranges), state="uploading", kind=kind,
                     job=job_name(job), mode=job.mode, spec=asdict(job), timeout=plan.cap_seconds(job, len(ranges)),
                     max_cost=job.max_cost, start=job.frame_start, end=job.frame_end, fps=job.fps, **extra)


def begin_test(job: Job) -> dict:
    """A 2-frame test render on the user's own GPU, to measure startup and seconds per frame."""
    if job.mode != "blender":
        raise GpuflareError("invalid_job", "A test render is only available for Blender jobs.")
    try:
        job.validate()
    except ValueError as e:
        raise GpuflareError("invalid_job", str(e)) from e
    frames = job.frame_end - job.frame_start + 1
    mid = job.frame_start + (frames - 1) // 2                      # middle of the range, not frame 1
    n = min(3, frames)                                             # 3 consecutive frames: the 1st is warm-up, the rest steady
    first = min(mid, job.frame_end - n + 1)
    test = replace(job, count=1, min_chunk=1, frame_start=first, frame_end=first + n - 1,
                   max_cost=min(job.max_cost, TEST_MAX_COST))
    target = {"frames": frames, "containers": len(plan.frame_ranges(job)), "gpu": job.gpu}
    return begin(test, kind="test", target=target, origin=asdict(job))   # origin: the full job, so Repeat can re-test it


def execute(run_id: str, on_warning: Callable[[str], None] | None = None) -> dict:
    """Preflight, upload and spawn for a run created by begin(). Any failure is stored on the record
    as state 'failed' plus error {code, message}, then raised."""
    run = state.get(run_id)
    job = Job(**run["spec"])
    try:
        pf = preflight.preflight(job)
        if not pf["ok"]:
            raise GpuflareError("preflight", "; ".join(pf["errors"]))
        for w in pf["warnings"]:
            if on_warning:
                on_warning(w)
        state.update(run_id, warnings=pf["warnings"])
        if state.get(run_id)["state"] == "cancelled":
            return state.get(run_id)
        entry = upload(job)
        if state.get(run_id)["state"] == "cancelled":
            return state.get(run_id)
        name = job_name(job)
        ranges = plan.frame_ranges(job)
        vol = modal.Volume.from_name(VOLUME, create_if_missing=True, version=2)
        app = modal.App(f"gpuflare-{name}")
        kw = dict(image=image(job), volumes={remote.ROOT: vol}, timeout=run["timeout"],
                  retries=modal.Retries(max_retries=RETRIES, initial_delay=5.0), single_use_containers=True)
        if job.mode == "blender":
            test = run.get("kind") == "test"
            fn = app.function(gpu=job.gpu, **kw)(remote.render_chunk)
            args = [(name, entry, s, e, job.device, TEST_FRAMES if test else "frames", test) for s, e in ranges]
        else:
            fn = app.function(gpu=job.gpu, **kw)(remote.run_script)
            args = [(name, entry)]
        with modal.enable_output(), app.run(detach=True):
            spawned = time.time()
            calls = [fn.spawn(*a) for a in args]
            # Record the run HERE, inside the block: leaving it can wait on log streaming while containers already
            # work, and until the call ids are saved the run looks like "uploading" and Stop cannot reach them.
            with state.LOCK:                  # a cancel may have arrived while we were spawning
                if state.get(run_id)["state"] == "cancelled":
                    for c in calls:
                        c.cancel()
                else:
                    state.update(run_id, calls=[c.object_id for c in calls], app_id=app.app_id, app=app.name,
                                 state="running", spawned=spawned)
        return state.get(run_id)
    except GpuflareError as e:
        _fail_launch(run_id, e)
        raise
    except Exception as e:
        err = GpuflareError("launch_failed", f"Could not start the run: {e}")
        _fail_launch(run_id, err)
        raise err from e


def _fail_launch(run_id: str, e: GpuflareError) -> None:
    """Mark a launch as failed, but never a run whose containers were already started."""
    with state.LOCK:
        if state.get(run_id)["state"] == "uploading":
            state.update(run_id, state="failed", error={"code": e.code, "message": e.message}, finished=time.time())


def launch(job: Job, on_warning: Callable[[str], None] | None = None) -> dict:
    """begin + execute in one blocking call (the CLI path)."""
    return execute(begin(job)["id"], on_warning)


def derive_state(done: int, failed: int, capped: int, running: int, current: str) -> str:
    """Overall run state from container counts. A cancelled run stays cancelled."""
    if current == "cancelled":
        return "cancelled"
    if running:
        return "running"
    if capped:
        return "capped"       # Modal killed a container at the spend-cap timeout
    return "failed" if failed else "done"


def _frame_names(run: dict) -> set[str] | None:
    """File names of the frames present on the volume (Blender runs); None if they can't be listed."""
    if run.get("mode") != "blender" or run.get("kind") == "test" or "end" not in run or "start" not in run:
        return None
    try:
        vol = modal.Volume.from_name(run["volume"], version=2)
        return {Path(e.path).name for e in vol.listdir(f"{run['job']}/frames")}
    except Exception:
        return None


def frame_progress(run: dict, names: set[str] | None = None) -> dict | None:
    """Frames present on the volume. Counts file names only, never reads partial files."""
    if run.get("mode") != "blender" or run.get("kind") == "test" or "end" not in run or "start" not in run:
        return None
    total = run["end"] - run["start"] + 1
    names = names if names is not None else _frame_names(run)
    if names is None:
        return {"done": None, "total": total}
    return {"done": sum(1 for n in range(run["start"], run["end"] + 1) if f"frame_{n:04d}.png" in names), "total": total}


def build_chunks(run: dict, names: set[str] | None, call_states: list[str]) -> list[dict] | None:
    """Per-container progress: which frames each GPU owns, how many are saved, and what it is doing."""
    if run.get("mode") != "blender" or run.get("kind") == "test" or not run.get("spec"):
        return None
    ranges = plan.frame_ranges(Job(**run["spec"]))
    out = []
    for i, (a, b) in enumerate(ranges):
        total = b - a + 1
        done = None if names is None else sum(1 for n in range(a, b + 1) if f"frame_{n:04d}.png" in names)
        cs = call_states[i] if i < len(call_states) else "running"
        if cs == "running":
            cs = "starting" if not done else "rendering"       # no frame yet = still cold-starting
        elif cs == "cancelled":
            cs = "stopped"
        out.append({"index": i, "start": a, "end": b, "total": total, "done": done, "state": cs})
    return out


def measure_test(run: dict) -> dict:
    """Startup and steady per-frame time of a finished test render, from the PNG modification times."""
    vol = modal.Volume.from_name(run["volume"], version=2)
    try:
        data = json.loads(b"".join(vol.read_file(f"{run['job']}/{TEST_FRAMES}/timing.json")))
    except Exception:
        return {"error": "timing data not found on the volume"}
    return plan.estimate_from_timing(data, run["spawned"], run["gpu"], run["target"])


def status(run: dict) -> dict:
    now = time.time()
    if run["state"] in ("uploading", "failed") or not run.get("calls"):
        end = run.get("finished") or now
        return {"state": run["state"], "containers": {"total": 0, "done": 0, "running": 0, "failed": 0},
                "frames": None, "chunks": None, "elapsed_s": end - run["started"], "cost_so_far": 0.0,
                "cost_final": run.get("cost", 0.0), "cost_includes": COST_INCLUDES}
    cstates = []
    for cid in run["calls"]:
        try:
            modal.FunctionCall.from_id(cid).get(timeout=0)
            cstates.append("done")
        except mexc.FunctionTimeoutError:       # order matters: both of these subclass TimeoutError
            cstates.append("capped")
        except mexc.OutputExpiredError:
            cstates.append("done")              # old result expired after finishing
        except TimeoutError:
            cstates.append("running")           # not ready yet = still running
        except Exception:
            cstates.append("failed")
    done, failed, capped = cstates.count("done"), cstates.count("failed"), cstates.count("capped")
    total = len(cstates)
    running = cstates.count("running")
    st = derive_state(done, failed, capped, running, run.get("state", "running"))
    if st == "cancelled":                       # cancel takes a moment to reach Modal; don't show phantom runners
        cstates = ["cancelled" if c == "running" else c for c in cstates]
        failed, running = failed + running, 0
    if st != run.get("state") or (st != "running" and not run.get("finished")):
        fields = {"state": st}
        if st != "running":
            fields["finished"] = run.get("finished") or now
            if "cost" not in run:               # GPU time x rate; approximate (containers end at different moments)
                dur = max(fields["finished"] - run.get("spawned", fields["finished"]), 0)
                fields["cost"] = round(total * dur * rate(run["gpu"]), 4)
        if st == "failed" and not run.get("error"):
            fields["error"] = {"code": "container_failed", "message": "A container failed. Open the logs to see why."}
        if st == "capped":
            fields["error"] = {"code": "capped", "message": f"Stopped at the spend cap (max ${run.get('max_cost')})."}
        run = state.update(run["id"], **fields)
        _remember(run)
    if st == "done" and run.get("kind") == "test" and "estimate" not in run:
        try:
            run = state.update(run["id"], estimate=measure_test(run))
            _remember(run)
        except Exception as e:
            run = state.update(run["id"], estimate={"error": f"could not measure: {e}"})
    end = run.get("finished") or now
    cost = min(end - run["started"], run.get("timeout", end - run["started"])) * running * rate(run["gpu"])
    names = _frame_names(run)
    return {"state": st, "containers": {"total": total, "done": done, "running": running, "failed": failed + capped},
            "frames": frame_progress(run, names), "chunks": build_chunks(run, names, cstates),
            "elapsed_s": end - run["started"], "cost_so_far": cost, "cost_final": run.get("cost"),
            "cost_includes": COST_INCLUDES}


def _remember(run: dict) -> None:
    """Keep measured speeds so later estimates for the same scene/script use real numbers. Never raises."""
    try:
        spec = run.get("spec") or {}
        if not spec.get("entry"):
            return
        key = history.scene_key(run.get("origin", spec)["entry"])
        if run.get("kind") == "test" and run.get("estimate") and not run["estimate"].get("error") and run["estimate"].get("accurate"):
            e = run["estimate"]
            history.record(key, "frame", run["gpu"], s_per_frame=e["s_per_frame"], startup_s=e["startup_s"])
        elif run.get("kind") == "run" and spec.get("mode") == "script" and run.get("state") == "done" and run.get("spawned"):
            history.record(key, "script", run["gpu"], duration_s=run["finished"] - run["spawned"])
    except Exception:
        pass


def run_files(run: dict, limit: int = 500) -> dict:
    """Files a run produced on the volume (script results, or the rendered frames)."""
    sub = _pull_sub(run)
    vol = modal.Volume.from_name(run["volume"], version=2)
    try:
        entries = [e for e in vol.listdir(sub, recursive=True) if e.type == _FILE]
    except Exception:
        entries = []
    entries.sort(key=lambda e: e.path)
    return {"count": len(entries), "bytes": sum(e.size for e in entries), "truncated": len(entries) > limit,
            "files": [{"path": Path(e.path).relative_to(sub).as_posix(), "size": e.size} for e in entries[:limit]]}


def cancel(run: dict) -> str:
    """Cancel a run that is still going. Returns the run's final state; a run that already
    ended keeps its real state instead of being relabelled 'cancelled'."""
    with state.LOCK:
        cur = state.get(run["id"])
        if cur["state"] == "uploading":       # execute() sees this before spawning
            state.update(run["id"], state="cancelled", finished=time.time())
            return "cancelled"
    st = status(cur)["state"]
    if st != "running":
        return st
    for cid in cur["calls"]:
        modal.FunctionCall.from_id(cid).cancel()
    state.update(run["id"], state="cancelled", finished=time.time())
    return "cancelled"


class LogStream:
    """Iterator over a run's log lines that can be closed from another thread (stops the subprocess)."""

    def __init__(self, run: dict):
        self._p = subprocess.Popen([sys.executable, "-m", "modal", "app", "logs", run["app_id"]],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                   encoding="utf-8", errors="replace")

    def __iter__(self):
        try:
            for line in self._p.stdout:
                yield line.rstrip("\r\n")
        finally:
            self.close()

    def close(self) -> None:
        if self._p.poll() is None:
            self._p.terminate()


def log_lines(run: dict) -> LogStream:
    if not run.get("app_id"):
        raise GpuflareError("no_logs", "This run has not started yet, so there are no logs.")
    return LogStream(run)


def _pull_sub(run: dict) -> str:
    return run["job"] + ("/frames" if run["mode"] == "blender" else "/results")


def pull(run: dict, dest: str | Path, progress: Callable[[int, int, int, int], None] | None = None) -> dict:
    """Download results into dest/<frames|results>/. progress(files_done, files_total, bytes_done, bytes_total).
    Files already present with the right size are skipped, so an interrupted pull resumes."""
    sub = _pull_sub(run)
    vol = modal.Volume.from_name(run["volume"], version=2)
    try:
        entries = [e for e in vol.listdir(sub, recursive=True) if e.type == _FILE]
    except Exception as e:
        raise GpuflareError("pull_failed", f"Could not list results: {e}") from e
    if not entries:
        raise GpuflareError("nothing_to_pull", "No result files yet.")
    root = Path(dest) / Path(sub).name
    total_bytes = sum(e.size for e in entries)
    files_done = bytes_done = 0
    for e in entries:
        out = root / Path(e.path).relative_to(sub)
        out.parent.mkdir(parents=True, exist_ok=True)
        if not (out.exists() and out.stat().st_size == e.size):
            tmp = out.with_name(out.name + ".part")
            try:
                with open(tmp, "wb") as f:
                    vol.read_file_into_fileobj(e.path, f)
                os.replace(tmp, out)
            except Exception as err:
                tmp.unlink(missing_ok=True)
                raise GpuflareError("pull_failed", f"Download failed at {out.name}: {err}") from err
        files_done += 1
        bytes_done += e.size
        if progress:
            progress(files_done, len(entries), bytes_done, total_bytes)
    return {"dest": str(root), "files": files_done, "bytes": bytes_done}


def fetch_frame(run: dict, frame: int, dest: str | Path) -> bool:
    """Fetch one finished frame into dest. False if it isn't there yet or isn't a complete PNG."""
    vol = modal.Volume.from_name(run["volume"], version=2)
    tmp = Path(str(dest) + ".part")
    try:
        with open(tmp, "wb") as f:
            vol.read_file_into_fileobj(f"{run['job']}/frames/frame_{frame:04d}.png", f)
    except Exception:
        tmp.unlink(missing_ok=True)
        return False
    if not media.png_complete(tmp):
        tmp.unlink(missing_ok=True)
        return False
    os.replace(tmp, dest)
    return True
