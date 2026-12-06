"""Code that runs INSIDE Modal containers. Stdlib only at import time."""
import json
import os
import re
import subprocess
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


def run_script(job: str, entry: str) -> str:
    _reload()
    base = Path(ROOT, job)
    for d in ("data", "results", "ckpt"):
        (base / d).mkdir(parents=True, exist_ok=True)
        if not os.path.lexists(f"/{d}"):
            os.symlink(base / d, f"/{d}")   # user scripts use /data, /results, /ckpt
    try:
        subprocess.run(["python", "-u", str(base / "in" / entry)], check=True, cwd=base / "in")
    finally:
        _commit()
    return "script finished"
