"""Optional local frames -> mp4. Runs on the user's PC with their ffmpeg, never on cloud GPUs."""
import shutil
import subprocess
from pathlib import Path


def join_local(frames_dir: str | Path, start: int, fps: int, out: str | Path) -> Path:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg not found on PATH (install it, e.g. `winget install ffmpeg`)")
    subprocess.run(["ffmpeg", "-y", "-framerate", str(fps), "-start_number", str(start),
                    "-i", str(Path(frames_dir) / "frame_%04d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", str(out)], check=True)
    return Path(out)
