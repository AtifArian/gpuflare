"""Code that runs INSIDE Modal containers. Stdlib only at import time."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

ROOT = "/vol"


def _commit():
    import modal
    modal.Volume.from_name(os.environ["GPUFLARE_VOLUME"]).commit()


def _reload():
    import modal
    modal.Volume.from_name(os.environ["GPUFLARE_VOLUME"]).reload()


def _missing_runs(frames_dir: Path, start: int, end: int):
    have = {int(m.group(1)) for f in frames_dir.glob("frame_*.png") if (m := re.match(r"frame_(\d+)\.png", f.name))}
    runs, cur = [], None
    for n in range(start, end + 1):
        if n in have:
            cur = None
        elif cur is None:
            cur = [n, n]; runs.append(cur)
        else:
            cur[1] = n
    return runs


def render_chunk(job: str, blend: str, start: int, end: int, device: str,
                 frames_sub: str = "frames", fresh: bool = False) -> str:
    """fresh=True (test renders) deletes existing frames in the range first, so a repeat test measures real work."""
    t_entry = time.time()
    _reload()
    out = Path(ROOT, job, frames_sub)
    out.mkdir(parents=True, exist_ok=True)
    seen: dict[int, float] = {}
    stop = threading.Event()
    watcher = None
    if fresh:
        for n in range(start, end + 1):
            (out / f"frame_{n:04d}.png").unlink(missing_ok=True)
        # test render: note, with sub-second precision, when each frame first appears
        watcher = threading.Thread(target=_watch, args=(out, start, end, stop, seen), daemon=True)
        watcher.start()
    t_blender = time.time()
    try:
        # a retried container skips frames that already exist
        for s, e in _missing_runs(out, start, end):
            subprocess.run(["/opt/blender/blender", "-b", f"{ROOT}/{job}/in/{blend}",
                            "-o", f"{out}/frame_####", "-F", "PNG",
                            "-s", str(s), "-e", str(e), "-a", "--", "--cycles-device", device], check=True)
    finally:
        if watcher:
            stop.set()
            watcher.join(2)
            _scan(out, start, end, seen)
            (out / "timing.json").write_text(json.dumps(
                {"entry": t_entry, "blender_start": t_blender, "frames": {str(k): v for k, v in seen.items()}}))
        _commit()
    return f"frames {start}-{end} done"


def _scan(out: Path, start: int, end: int, seen: dict) -> None:
    for n in range(start, end + 1):
        if n not in seen and (out / f"frame_{n:04d}.png").exists():
            seen[n] = time.time()


def _watch(out: Path, start: int, end: int, stop: threading.Event, seen: dict) -> None:
    while not stop.is_set():
        _scan(out, start, end, seen)
        stop.wait(0.05)


def join_frames(job: str, start: int, end: int, fps: int, complete: bool, frames_sub: str = "frames") -> str:
    """Optional cloud version of the local join, run on a CPU container."""
    from .join import join_local
    _reload()
    tmp = Path(tempfile.gettempdir(), f"{job}.mp4")   # ffmpeg seeks while writing; give it a normal disk
    join_local(Path(ROOT, job, frames_sub), start, fps, tmp, end, complete)
    shutil.copyfile(tmp, Path(ROOT, job, f"{job}.mp4"))
    _commit()
    return f"{job}.mp4"


def fetch_kaggle(handle: str) -> str:
    """Download a public Kaggle dataset onto the volume (CPU container). Kept there, so the next run skips it."""
    os.environ["KAGGLEHUB_CACHE"] = f"{ROOT}/_kaggle"
    import kagglehub
    _reload()
    try:
        path = kagglehub.dataset_download(handle)
    except Exception as e:
        raise RuntimeError(f"Kaggle would not give out {handle!r}: it may be private, ask you to accept rules, "
                           f"or the link is wrong. ({e})") from None
    _commit()
    return path


def _link(target: Path, name: str) -> None:
    os.makedirs(os.path.dirname(name), exist_ok=True)
    if not os.path.lexists(name):
        os.symlink(target, name)


def _files(folder: Path) -> set[Path]:
    return {p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts}


def run_script(job: str, entry: str, data_dir: str = "", slug: str = "") -> str:
    _reload()
    base = Path(ROOT, job)
    for d in ("data", "results", "ckpt"):
        (base / d).mkdir(parents=True, exist_ok=True)
    data = Path(data_dir) if data_dir else base / "data"
    _link(data, "/data")                    # user scripts use /data, /results, /ckpt
    _link(base / "results", "/results")
    _link(base / "ckpt", "/ckpt")
    _link(base / "results", "/kaggle/working")          # so a Kaggle notebook runs without edits
    if slug:
        _link(data, f"/kaggle/input/{slug}")
    work = base / "in"
    before = _files(work)
    try:
        subprocess.run(["python", "-u", str(work / entry)], check=True, cwd=work)
    finally:
        for new in _files(work) - before:   # df.to_csv("submission.csv") counts as a result too
            out = base / "results" / new.relative_to(work)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(new), str(out))
        _commit()
    return "script finished"
