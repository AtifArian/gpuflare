"""Free pre-run checks and scene/script inspection: no upload, no Modal calls, no spend."""
from __future__ import annotations

import glob
import json
import shutil
import subprocess
import threading
from pathlib import Path

from . import blend, datasets, notebook, plan, projects
from .job import Job

_BPY_INFO = (
    "import bpy, json\n"
    "s = bpy.context.scene; r = s.render\n"
    "info = {'engine': r.engine, 'res_x': r.resolution_x, 'res_y': r.resolution_y, 'res_pct': r.resolution_percentage,\n"
    "        'frame_start': s.frame_start, 'frame_end': s.frame_end, 'fps': r.fps,\n"
    "        'unpacked': [i.filepath for i in bpy.data.images\n"
    "                     if i.source in ('FILE','SEQUENCE','MOVIE') and not i.packed_file and i.filepath]}\n"
    "print('GF_INFO:' + json.dumps(info))\n"
)
_ENGINES = {"BLENDER_EEVEE_NEXT": "Eevee", "BLENDER_EEVEE": "Eevee", "CYCLES": "Cycles", "BLENDER_WORKBENCH": "Workbench"}
CLOUD_PYTHON = "3.11"


def check_script(entry: str | Path) -> str | None:
    """Return an error message if the .py/.ipynb cannot even compile, else None."""
    entry = Path(entry)
    try:
        src = notebook.ipynb_to_py(entry)[0] if entry.suffix == ".ipynb" else entry.read_text(encoding="utf-8")
    except (OSError, ValueError, KeyError) as e:
        return f"Cannot read {entry.name}: {e}"
    try:
        compile(src, entry.name, "exec")
    except SyntaxError as e:
        return f"Syntax error in {entry.name} line {e.lineno}: {e.msg}"
    return None


def find_blender() -> str | None:
    """Local Blender for the scene check: PATH first, then the standard install folders."""
    found = shutil.which("blender")
    if found:
        return found
    for pattern in (r"C:\Program Files\Blender Foundation\Blender *\blender.exe",
                    "/Applications/Blender.app/Contents/MacOS/Blender"):
        hits = sorted(glob.glob(pattern))
        if hits:
            return hits[-1]
    return None


_SCENES: dict[tuple, dict] = {}          # (path, size, mtime) -> what Blender said about it
_SCENE_LOCK = threading.Lock()           # one Blender at a time


def blend_info(blend_file: str | Path) -> dict | None:
    """Engine, resolution, frame range, fps and unpacked image files, read by a local Blender in the background.
    None means the check could not run (no local Blender, or it failed)."""
    try:
        st = Path(blend_file).stat()
        key = (str(Path(blend_file).resolve()), st.st_size, st.st_mtime_ns)
    except OSError:
        return None
    with _SCENE_LOCK:
        if key not in _SCENES:
            info = _run_blender(blend_file)
            if info is None:
                return None                  # not remembered: Blender may be installed or fixed later
            _SCENES[key] = info
        return _SCENES[key]


def _run_blender(blend_file: str | Path) -> dict | None:
    exe = find_blender()
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "--disable-autoexec", "-b", str(blend_file), "--python-expr", _BPY_INFO],
                           capture_output=True, text=True, errors="replace", timeout=180)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    for ln in r.stdout.splitlines():
        if ln.startswith("GF_INFO:"):
            try:
                return json.loads(ln[8:])
            except ValueError:
                return None
    return None


def _scene_summary(info: dict) -> dict:
    return {"engine": _ENGINES.get(info["engine"], info["engine"]),
            "resolution": [info["res_x"] * info["res_pct"] // 100, info["res_y"] * info["res_pct"] // 100],
            "frame_start": info["frame_start"], "frame_end": info["frame_end"], "fps": info["fps"],
            "unpacked": info["unpacked"]}


def inspect(mode: str, entry: str) -> dict:
    """What the New job wizard shows after you pick a file. Never raises: problems go in `errors`."""
    errors: list[str] = []
    out: dict = {"mode": mode, "errors": errors, "warnings": []}
    p = Path(entry) if entry else None
    if not p or not p.is_file():
        errors.append(f"File not found: {entry}")
        out["ok"] = False
        return out
    out["name"] = p.name
    if mode == "blender":
        try:
            out["blender_version"] = blend.blend_version(p)
        except ValueError as e:
            errors.append(f"{p.name}: {e}")
        info = blend_info(p)
        out["scene_checked"] = info is not None
        if info:
            out.update(_scene_summary(info))
        else:
            out["warnings"].append("Local Blender not found, so resolution, frame range and textures were not checked. "
                                   "Make sure textures are packed.")
    else:
        err = check_script(p)
        if err:
            errors.append(err)
        folder = p.parent
        req = folder / "requirements.txt"
        found = projects.analyze(p)
        wanted, unknown = projects.packages(p, found)
        size = projects.size_of(folder, found["files"])
        out.update(python=CLOUD_PYTHON, requirements=str(req) if req.is_file() else None, folder=str(folder),
                   notebook=p.suffix == ".ipynb", size_bytes=p.stat().st_size,
                   sends=[f.as_posix() for f in found["files"]], sends_bytes=size,
                   packages=wanted, unknown_imports=unknown)
        if size > projects.MAX_BYTES:
            errors.append(f"The files your code uses are {size / 1e6:.0f} MB. Put the big ones in a data folder "
                          "and read them from /data.")
    out["ok"] = not errors
    return out


def preflight(job: Job) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    detected: dict = {}
    try:
        job.validate()
    except ValueError as e:
        errors.append(str(e))
    entry = Path(job.entry) if job.entry else None
    if entry and not entry.is_file():
        errors.append(f"File not found: {job.entry}")
    if job.data and not datasets.kaggle_handle(job.data):
        if problem := datasets.kaggle_problem(job.data):
            errors.append(problem)
        elif not Path(job.data).is_dir():
            errors.append(f"Data folder not found: {job.data}")
    if job.requirements and not Path(job.requirements).is_file():
        errors.append(f"requirements file not found: {job.requirements}")
    if job.project:
        proj = Path(job.project)
        if not proj.is_dir():
            errors.append(f"Project folder not found: {job.project}")
        elif entry and entry.is_file() and proj.resolve() not in entry.resolve().parents:
            errors.append("The script must be inside the project folder.")
        elif (s := projects.summarize(proj))["bytes"] > projects.MAX_BYTES:
            errors.append(f"The project folder is {s['bytes'] / 1e6:.0f} MB (limit {projects.MAX_BYTES // 2**20} MB). "
                          "Move big data to the Data folder.")
        elif s["bytes"] > projects.WARN_BYTES:
            warnings.append(f"The project folder is {s['bytes'] / 1e6:.0f} MB; every run re-uploads it.")
    if errors:
        return {"ok": False, "errors": errors, "warnings": warnings, "detected": detected}

    containers = len(plan.frame_ranges(job))
    cap = plan.cap_seconds(job, containers)
    detected.update(containers=containers, cap_seconds=cap, gpu_rate_per_s=plan.rate(job.gpu),
                    prices_updated=plan.PRICES_UPDATED)
    if cap < 600:
        warnings.append(f"Spend cap allows only {cap}s per container; a real run may be stopped early. Raise max_cost.")
    if containers > 10:
        warnings.append("Modal's Starter plan runs 10 GPUs at once; extra containers will queue.")

    if job.mode == "blender":
        try:
            detected["blender_version"] = blend.blend_version(entry)
            detected["blender_download"] = plan.blender_url(job)
        except ValueError as e:
            errors.append(f"{entry.name}: {e}")
        detected["frames"] = job.frame_end - job.frame_start + 1
        if containers < job.count:
            warnings.append(f"Using {containers} container(s), not {job.count}: chunks are kept at least "
                            f"{job.min_chunk} frames because each one pays 1-2 min of startup.")
        info = blend_info(entry)
        missing = info["unpacked"] if info else None
        if missing is None:
            warnings.append("Texture check skipped (local Blender not found). Make sure textures are packed.")
        elif missing:
            shown = ", ".join(missing[:3]) + (" ..." if len(missing) > 3 else "")
            warnings.append(f"{len(missing)} image file(s) are not packed and will render pink in the cloud: {shown}")
        detected["textures_checked"] = missing is not None
        detected["unpacked"] = missing or []
    else:
        err = check_script(entry)
        if err:
            errors.append(err)
        elif not job.project:
            found = projects.analyze(entry)
            if projects.size_of(entry.resolve().parent, found["files"]) > projects.MAX_BYTES:
                errors.append("The files your code uses are too big to send each run. Put them in a data folder.")
            unknown = projects.packages(entry, found)[1] if not job.requirements else []
            if unknown:
                warnings.append(f"Not sure which package provides: {', '.join(unknown)}. If the run fails on that import, "
                                "add a requirements.txt.")
    return {"ok": not errors, "errors": errors, "warnings": warnings, "detected": detected}
