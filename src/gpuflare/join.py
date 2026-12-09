"""Optional frames -> mp4. Runs on the user's PC with their ffmpeg, or on a Modal CPU container if they ask.
Never on cloud GPUs."""
import re
import shutil
import subprocess
from pathlib import Path


def count_frames(frames_dir: str | Path, start: int, end: int | None = None, complete: bool = False) -> int:
    """How many frames to encode. ffmpeg stops silently at the first missing number, so a gap is an error here.
    complete=True (the render finished): every frame up to `end` must be there, or the video would be short."""
    have = {int(m.group(1)) for f in Path(frames_dir).glob("frame_*.png") if (m := re.fullmatch(r"frame_(\d+)\.png", f.name))}
    have = {n for n in have if n >= start and (end is None or n <= end)}
    if not have:
        raise RuntimeError(f"No frames from {start} on in {frames_dir}. Download them first.")
    last = end if complete and end is not None else max(have)
    missing = [n for n in range(start, last + 1) if n not in have]
    if missing:
        raise RuntimeError(f"{len(missing)} frame(s) are missing, starting at frame {missing[0]}. Download them, then join.")
    return last - start + 1


def join_local(frames_dir: str | Path, start: int, fps: int, out: str | Path,
               end: int | None = None, complete: bool = False) -> Path:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not found on PATH (install it, e.g. `winget install ffmpeg`)")
    n = count_frames(frames_dir, start, end, complete)
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-framerate", str(fps), "-start_number", str(start),
                    "-i", str(Path(frames_dir) / "frame_%04d.png"), "-frames:v", str(n),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", str(out)], check=True)
    return Path(out)
