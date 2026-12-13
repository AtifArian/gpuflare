"""Turns a Job into Modal calls. Needs a Modal login; the logic that doesn't lives in plan/preflight/state."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, replace
from pathlib import Path
from typing import Callable

import modal
import modal.exception as mexc

from . import datasets, estimate, history, media, notebook, plan, preflight, projects, remote, state
from .errors import GpuflareError
from .job import Job
from .plan import COST_INCLUDES, PRICES, RETRIES, job_name, rate  # noqa: F401  (re-exported)

VOLUME = "gpuflare-files"
TEST_FRAMES = "frames-test"      # test renders write here so they never collide with real frames
TEST_MAX_COST = 0.5              # a 2-frame test must stay cheap whatever the job's own cap is
_FILE = 1                        # modal FileEntry.type value for a regular file
PULL_AT_ONCE = 24                # files downloaded together (Modal's own CLI allows itself up to 64 requests)
JOIN_TIMEOUT = 3600              # bounds what a stuck cloud join can cost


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
        elif wanted := projects.packages(job.entry)[0]:      # no requirements.txt: install what the code imports
            img = img.pip_install(*wanted)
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
    folder = "" if datasets.kaggle_handle(job.data) else job.data       # Kaggle data is fetched in the cloud
    extra = [] if project else projects.analyze(original)["files"]      # modules and files the script uses
    if folder:
        h = hashlib.sha256()
        for f in sorted(Path(folder).rglob("*")):
            if f.is_file():
                h.update(f.relative_to(folder).as_posix().encode())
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
        for rel in extra:
            b.put_file(str(original.resolve().parent / rel), f"{name}/in/{rel.as_posix()}")
            sent.add(rel.as_posix())
        b.put_file(str(entry), f"{name}/in/{entry_rel}")
        if job.requirements and "requirements.txt" not in sent:
            b.put_file(job.requirements, f"{name}/in/requirements.txt")
        if folder and old.decode() != data_hash:
            print("uploading data folder...", file=sys.stderr)
            b.put_directory(folder, f"{name}/data")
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
    extra.setdefault("scene_key", history.scene_key(job.entry))   # the file as launched: it may be edited meanwhile
    if job.mode == "blender" and kind == "run":
        extra["version"] = f"{extra['scene_key']}|{job.blender_build}"
        extra["frames_dir"] = _frames_dir_for(job, extra["version"])
    return state.add(f"gpuflare-{job_name(job)}", [], VOLUME, job.gpu, len(ranges), state="uploading", kind=kind,
                     job=job_name(job), mode=job.mode, spec=asdict(job), timeout=plan.cap_seconds(job, len(ranges)),
                     max_cost=job.max_cost, start=job.frame_start, end=job.frame_end, fps=job.fps, **extra)


def _frames_dir_for(job: Job, version: str) -> str:
    """Where this render's frames live on the volume. A run only skips frames that are already in its folder, so
    each version of a scene gets its own: an edited scene renders fresh, a retry of the same one resumes, and
    nothing already rendered is ever deleted."""
    for r in state.list_runs():
        if r.get("job") != job_name(job) or r.get("mode") != "blender" or r.get("kind") != "run":
            continue
        if r.get("version") == version:
            return r["frames_dir"]
        spec = r.get("spec") or {}
        entry = Path(job.entry)
        if (not r.get("version") and spec.get("entry") == job.entry and spec.get("blender_build", "") == job.blender_build
                and entry.is_file() and entry.stat().st_mtime <= r["started"]):
            return "frames"             # rendered before folders had versions, and the file is unchanged since
    return "frames-" + time.strftime("%m%d-%H%M%S")


def _frames_dir(run: dict) -> str:
    return run.get("frames_dir") or "frames"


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
            args = [(name, entry, s, e, job.device, TEST_FRAMES if test else _frames_dir(run), test) for s, e in ranges]
        else:
            fn = app.function(gpu=job.gpu, **kw)(remote.run_script)
            handle = datasets.kaggle_handle(job.data)
            fetch = None
            if handle:                      # on a CPU container, so no GPU is paid for while data downloads
                img = (modal.Image.debian_slim(python_version="3.11").pip_install("kagglehub")
                       .env({"GPUFLARE_VOLUME": VOLUME}).add_local_python_source("gpuflare"))
                fetch = app.function(image=img, volumes={remote.ROOT: vol}, cpu=2, timeout=JOIN_TIMEOUT)(remote.fetch_kaggle)
            slug = handle.split("/")[1] if handle else Path(job.data).name if job.data else ""
        with modal.enable_output(), app.run(detach=True):
            if job.mode == "script":
                args = [(name, entry, fetch.remote(handle) if fetch else "", slug)]
                if state.get(run_id)["state"] == "cancelled":
                    return state.get(run_id)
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


def _frame_names(run: dict) -> dict[str, float] | None:
    """Frames present on the volume (Blender runs), name -> time written; None if they can't be listed."""
    if run.get("mode") != "blender" or run.get("kind") == "test" or "end" not in run or "start" not in run:
        return None
    try:
        vol = modal.Volume.from_name(run["volume"], version=2)
        return {Path(e.path).name: getattr(e, "mtime", 0) for e in vol.listdir(f"{run['job']}/{_frames_dir(run)}")}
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
    if st == "done" and names is not None:
        _learn(run, names)
    return {"state": st, "containers": {"total": total, "done": done, "running": running, "failed": failed + capped},
            "frames": frame_progress(run, names), "chunks": build_chunks(run, names, cstates),
            "elapsed_s": end - run["started"], "cost_so_far": cost, "cost_final": run.get("cost"),
            "cost_includes": COST_INCLUDES}


def _launch_key(run: dict) -> str | None:
    """history key of the scene as it was when the run started; None if that can't be known any more."""
    if run.get("scene_key"):
        return run["scene_key"]
    entry = Path((run.get("origin") or run.get("spec") or {}).get("entry") or "")
    if entry.is_file() and entry.stat().st_mtime <= run["started"]:     # runs made before the key was stored
        return history.scene_key(entry)
    return history.tested_key(entry, run["started"]) if entry.name else None    # saved again since, but tested first


def _learn(run: dict, frames: dict[str, float]) -> None:
    """Once per finished render, keep what it really took so later estimates use it. Never raises."""
    if run.get("mode") != "blender" or run.get("kind") != "run" or not run.get("spawned"):
        return
    try:
        key = _launch_key(run)
        if not key:
            return
        with state.LOCK:                      # the log stream and the page poll can both see the run finish
            if state.get(run["id"]).get("learned"):
                return
            state.update(run["id"], learned=True)
        known = history.latest(key, "frame")
        near = known.get(run["gpu"]) or next(iter(known.values()), {})
        startup = near.get("startup_s", estimate.STARTUP_DEFAULT)
        s_per_frame = plan.measure_render(frames, run["start"], run["end"], run["count"], run["spawned"], startup)
        if s_per_frame:
            history.record_render(key, run["gpu"], s_per_frame, startup)
    except Exception:
        pass


def _remember(run: dict) -> None:
    """Keep measured speeds so later estimates for the same scene/script use real numbers. Never raises."""
    try:
        spec = run.get("spec") or {}
        if not spec.get("entry"):
            return
        key = _launch_key(run)
        if not key:
            return
        if run.get("kind") == "test" and run.get("estimate") and not run["estimate"].get("error") and run["estimate"].get("accurate"):
            e = run["estimate"]
            history.record(key, "frame", run["gpu"], s_per_frame=e["s_per_frame"], startup_s=e["startup_s"])
        elif run.get("kind") == "run" and spec.get("mode") == "script" and run.get("state") == "done" and run.get("spawned"):
            history.record(key, "script", run["gpu"], duration_s=run["finished"] - run["spawned"])
    except Exception:
        pass


def run_files(run: dict, dest: str | Path | None = None) -> dict:
    """Files a run produced on the volume (script results, or the rendered frames). With dest, each one also says
    whether it is already on this computer, by the same rule pull() uses to skip it."""
    sub = _pull_sub(run)
    vol = modal.Volume.from_name(run["volume"], version=2)
    try:
        entries = [e for e in vol.listdir(sub, recursive=True) if e.type == _FILE]
    except Exception:
        entries = []
    entries.sort(key=lambda e: e.path)
    root = (Path(dest).expanduser() / Path(sub).name).resolve() if dest else None
    files = []
    for e in entries:
        rel = Path(e.path).relative_to(sub)
        files.append({"path": rel.as_posix(), "size": e.size, "local": bool(root) and _have(root / rel, e.size, e.mtime)})
    return {"count": len(files), "bytes": sum(e.size for e in entries), "folder": str(root) if root else None,
            "files": files}


def _have(path: Path, size: int, mtime: int) -> bool:
    """Is this volume file already on this computer? Size alone is not enough: a retrained model.pt is exactly as big
    as the old one. _download stamps each copy with the volume's time, so a later write to the volume shows as newer.
    (Copies made by 0.1.0 carry their download time, which is later still, so they are not fetched again.)"""
    try:
        st = path.stat()
    except OSError:
        return False
    return st.st_size == size and st.st_mtime >= mtime - 2      # FAT32 keeps times to 2 seconds only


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
    now = time.time()
    ran = min(max(now - cur.get("spawned", now), 0), cur.get("timeout") or now)
    # a stopped run was still billed for the time it ran; without this it shows as $0.00
    state.update(run["id"], state="cancelled", finished=now, cost=round(len(cur["calls"]) * ran * rate(cur["gpu"]), 4))
    return "cancelled"


class LogStream:
    """Iterator over a run's log lines that can be closed from another thread (stops the subprocess)."""

    def __init__(self, run: dict):
        follow = ["--follow"] if run.get("state") == "running" else []      # without it Modal prints once and quits
        self._p = subprocess.Popen([sys.executable, "-m", "modal", "app", "logs", run["app_id"], *follow],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                   encoding="utf-8", errors="replace",
                                   # piped, Windows gives the CLI cp1252, which cannot print Modal's progress bars,
                                   # and Python holds output back in a buffer
                                   env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"})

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
    return run["job"] + "/" + (_frames_dir(run) if run["mode"] == "blender" else "results")


def pull(run: dict, dest: str | Path, progress: Callable[[int, int, int, int], None] | None = None,
         only: list[str] | None = None, on_file: Callable[[str], None] | None = None) -> dict:
    """Download results into dest/<frames|results>/. progress(files_done, files_total, bytes_done, bytes_total).
    Files already present and unchanged (see _have) are skipped, so an interrupted pull resumes.
    only: download just these paths (as run_files names them). on_file(path) is told about each one that lands.
    Several files are fetched at once: one at a time spends most of its time waiting for the next request."""
    sub = _pull_sub(run)
    vol = modal.Volume.from_name(run["volume"], version=2)
    try:
        entries = [e for e in vol.listdir(sub, recursive=True) if e.type == _FILE]
    except Exception as e:
        raise GpuflareError("pull_failed", f"Could not list results: {e}") from e
    if only is not None:
        wanted = set(only)
        entries = [e for e in entries if Path(e.path).relative_to(sub).as_posix() in wanted]
    if not entries:
        raise GpuflareError("nothing_to_pull", "No result files yet.")
    root = (Path(dest).expanduser() / Path(sub).name).resolve()
    total_bytes = sum(e.size for e in entries)
    files_done = bytes_done = 0

    def landed(e) -> None:
        nonlocal files_done, bytes_done
        files_done += 1
        bytes_done += e.size
        if on_file:
            on_file(Path(e.path).relative_to(sub).as_posix())
        if progress:
            progress(files_done, len(entries), bytes_done, total_bytes)

    def fetch(e):
        out = root / Path(e.path).relative_to(sub)
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            _download(vol, e.path, out, e.mtime)
        except Exception as err:
            raise GpuflareError("pull_failed", f"Download failed at {out.name}: {err}") from err
        return e

    missing = []
    for e in entries:                       # count what is already here first, then fetch the rest
        if _have(root / Path(e.path).relative_to(sub), e.size, e.mtime):
            landed(e)
        else:
            missing.append(e)
    pool = ThreadPoolExecutor(max_workers=PULL_AT_ONCE)
    try:
        for done in as_completed([pool.submit(fetch, e) for e in missing]):
            landed(done.result())           # progress is only ever reported from this thread
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    return {"dest": str(root), "files": files_done, "bytes": bytes_done}


def _download(vol, remote_path: str, out: Path, mtime: int | None = None) -> None:
    """One volume file to disk. A half-written file never gets the real name."""
    tmp = out.with_name(out.name + ".part")
    try:
        with open(tmp, "wb") as f:
            vol.read_file_into_fileobj(remote_path, f)
        os.replace(tmp, out)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    if mtime:
        try:
            os.utime(out, (mtime, mtime))
        except OSError:
            pass                        # the file is complete; at worst it is downloaded again next time


def start_cloud_join(run: dict, fps: int) -> str:
    """Join the frames into an mp4 on Modal, on CPU only: a GPU must never be paid for to encode video."""
    vol = modal.Volume.from_name(run["volume"], version=2)
    app = modal.App(f"gpuflare-join-{run['job']}")
    img = (modal.Image.debian_slim(python_version="3.11").apt_install("ffmpeg")
           .env({"GPUFLARE_VOLUME": VOLUME}).add_local_python_source("gpuflare"))
    fn = app.function(image=img, volumes={remote.ROOT: vol}, cpu=8, timeout=JOIN_TIMEOUT)(remote.join_frames)
    with app.run(detach=True):              # keeps going if gpuflare is closed
        return fn.spawn(run["job"], run["start"], run["end"], fps, run["state"] == "done", _frames_dir(run)).object_id


def finish_cloud_join(run: dict, call_id: str, dest: str | Path) -> Path:
    """Wait for a cloud join and download the video into dest/<job>.mp4."""
    modal.FunctionCall.from_id(call_id).get()
    out = (Path(dest).expanduser() / f"{run['job']}.mp4").resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    _download(modal.Volume.from_name(run["volume"], version=2), f"{run['job']}/{run['job']}.mp4", out)
    return out


def fetch_frame(run: dict, frame: int, dest: str | Path) -> bool:
    """Fetch one finished frame into dest. False if it isn't there yet or isn't a complete PNG."""
    vol = modal.Volume.from_name(run["volume"], version=2)
    tmp = Path(str(dest) + ".part")
    try:
        with open(tmp, "wb") as f:
            vol.read_file_into_fileobj(f"{run['job']}/{_frames_dir(run)}/frame_{frame:04d}.png", f)
    except Exception:
        tmp.unlink(missing_ok=True)
        return False
    if not media.png_complete(tmp):
        tmp.unlink(missing_ok=True)
        return False
    os.replace(tmp, dest)
    return True
