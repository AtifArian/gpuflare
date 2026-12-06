"""Turns a Job into Modal calls. Needs a Modal login; unit-tested pieces live elsewhere."""
from __future__ import annotations

import hashlib
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import modal

from . import blend, chunks, notebook, remote, state
from .job import Job

VOLUME = "gpuflare-files"
try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib

PRICES = tomllib.loads((Path(__file__).parent / "prices.toml").read_text())["gpu"]
RETRIES = 1


def rate(gpu: str) -> float:
    return PRICES.get(gpu, PRICES.get(gpu.split(":")[0], 0.0011))  # unknown GPU: assume H100-ish


def job_name(job: Job) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "-" for c in Path(job.entry).stem)


def blender_url(job: Job) -> str:
    mm = blend.blend_version(job.entry)
    full = job.blender_build or f"{mm}.0"
    return f"https://download.blender.org/release/Blender{mm}/blender-{full}-linux-x64.tar.xz"


def image(job: Job) -> modal.Image:
    if job.mode == "blender":
        img = (modal.Image.debian_slim(python_version="3.11")
               .apt_install("wget", "xz-utils", "libx11-6", "libxi6", "libxxf86vm1", "libxfixes3",
                            "libxrender1", "libgl1", "libxkbcommon0", "libsm6", "libegl1")
               .run_commands(f"wget -q {blender_url(job)} -O /tmp/blender.tar.xz",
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
    if job.mode == "script":  # fail locally, free, instead of after a container start + retry
        try:
            compile(entry.read_text(encoding="utf-8"), entry.name, "exec")
        except SyntaxError as e:
            raise SystemExit(f"Syntax error in {entry.name} line {e.lineno}: {e.msg}")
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
    name = job_name(job)
    entry = upload(job)
    ranges = chunks.split_frames(job.frame_start, job.frame_end, job.count, job.min_chunk) if job.mode == "blender" else [None] * job.count
    n = len(ranges)
    # server-side cap: every container is killed after budget/(containers*rate) seconds, even if this PC sleeps
    timeout = max(60, min(86400, int(job.max_cost / (n * rate(job.gpu)))))
    vol = modal.Volume.from_name(VOLUME, create_if_missing=True, version=2)
    app = modal.App(f"gpuflare-{name}")
    kw = dict(image=image(job), volumes={remote.ROOT: vol}, timeout=timeout,
              retries=modal.Retries(max_retries=RETRIES, initial_delay=5.0), single_use_containers=True)
    if job.mode == "blender":
        fn = app.function(gpu=job.gpu, **kw)(remote.render_chunk)
        args = [(name, entry, s, e, job.device) for s, e in ranges]
    else:
        fn = app.function(gpu=job.gpu, **kw)(remote.run_script)
        args = [(name, entry)]   # one GPU container
    with modal.enable_output(), app.run(detach=True):
        calls = [fn.spawn(*a) for a in args]
        app_id = app.app_id
    return state.add(app.name, [c.object_id for c in calls], VOLUME, job.gpu, len(calls),
                     app_id=app_id, job=name, timeout=timeout, mode=job.mode,
                     start=job.frame_start, fps=job.fps)


def status(run: dict) -> dict:
    done = failed = 0
    for cid in run["calls"]:
        try:
            modal.FunctionCall.from_id(cid).get(timeout=0)
            done += 1
        except TimeoutError:
            pass
        except Exception:
            failed += 1
    total = len(run["calls"])
    running = total - done - failed
    elapsed = time.time() - run["started"]
    cost = min(elapsed, run.get("timeout", elapsed)) * running * rate(run["gpu"]) if running else None
    return {"total": total, "done": done, "failed": failed, "running": running, "elapsed": elapsed, "cost": cost}


def cancel(run: dict) -> None:
    for cid in run["calls"]:
        modal.FunctionCall.from_id(cid).cancel()


def pull(run: dict, dest: str) -> None:
    sub = run["job"] + ("/frames" if run["mode"] == "blender" else "/results")
    subprocess.run([sys.executable, "-m", "modal", "volume", "get", "--force", run["volume"], sub, dest], check=True)

