"""Which files of a script's folder get uploaded alongside it. Simple .gitignore support (names, globs,
trailing-slash directories); negation lines (!x) are not supported."""
from __future__ import annotations

import ast
import fnmatch
import os
import re
import sys
from pathlib import Path
from typing import Iterator

from . import notebook

DEFAULT_EXCLUDES = {".git", "__pycache__", ".venv", "venv", "env", "node_modules", ".idea", ".vscode",
                    ".ipynb_checkpoints", ".mypy_cache", ".pytest_cache", ".DS_Store", ".gpuflare"}
MAX_BYTES = 500 * 1024 * 1024        # refuse above this: big data belongs in the data folder (uploaded once, hashed)
WARN_BYTES = 100 * 1024 * 1024


def _patterns(folder: Path) -> list[tuple[str, bool]]:
    out = []
    try:
        lines = (folder / ".gitignore").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for ln in lines:
        ln = ln.strip()
        if not ln or ln.startswith(("#", "!")):
            continue
        out.append((ln.strip("/"), ln.endswith("/")))
    return out


def _ignored(rel: str, is_dir: bool, pats: list[tuple[str, bool]]) -> bool:
    parts = rel.split("/")
    if any(p in DEFAULT_EXCLUDES for p in parts) or (not is_dir and rel.endswith(".pyc")):
        return True
    for pat, dir_only in pats:
        if dir_only and not is_dir and not any(fnmatch.fnmatch(x, pat) for x in parts[:-1]):
            continue
        if fnmatch.fnmatch(rel, pat) or any(fnmatch.fnmatch(x, pat) for x in parts):
            return True
    return False


def iter_files(folder: str | Path) -> Iterator[Path]:
    """Yield paths relative to folder, skipping default excludes and .gitignore matches."""
    root = Path(folder)
    pats = _patterns(root)
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        dirnames[:] = [d for d in dirnames if not _ignored(f"{rel_dir}/{d}".lstrip("/"), True, pats)]
        for f in filenames:
            rel = f"{rel_dir}/{f}".lstrip("/")
            if not _ignored(rel, False, pats):
                yield Path(rel)


def summarize(folder: str | Path) -> dict:
    root = Path(folder)
    n = size = 0
    for rel in iter_files(root):
        try:
            size += (root / rel).stat().st_size
            n += 1
        except OSError:
            pass
    return {"files": n, "bytes": size}


# ---- what a script needs, so nobody has to say ------------------------------------------------------------
# import name -> pip name, for the packages students' notebooks use. Only these are installed automatically:
# guessing a pip name from any import could install a stranger's package of that name.
_SAME = ("numpy pandas scipy matplotlib seaborn plotly torch torchvision torchaudio torchmetrics transformers datasets "
         "tokenizers accelerate diffusers peft evaluate timm einops safetensors sentencepiece bitsandbytes xgboost "
         "lightgbm catboost tensorflow keras jax statsmodels optuna nltk spacy gensim albumentations ultralytics "
         "librosa soundfile h5py openpyxl pyarrow polars requests tqdm joblib wandb tensorboard kagglehub fastai "
         "lightning gradio").split()
PACKAGES = {**{n: n for n in _SAME}, "sklearn": "scikit-learn", "skimage": "scikit-image", "cv2": "opencv-python-headless",
            "PIL": "pillow", "bs4": "beautifulsoup4", "yaml": "pyyaml", "imblearn": "imbalanced-learn",
            "pytorch_lightning": "pytorch-lightning", "sentence_transformers": "sentence-transformers",
            "huggingface_hub": "huggingface-hub", "IPython": "ipython"}
_REQUIREMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]*(\[[A-Za-z0-9_,\-]+\])?([=<>~!]=?[A-Za-z0-9_.*]+)?")


def _source(path: Path) -> str:
    if path.suffix == ".ipynb":
        return notebook.ipynb_to_py(path)[0]
    return path.read_text(encoding="utf-8", errors="replace")


def _pip_lines(path: Path) -> list[str]:
    """Packages a notebook installs itself with `!pip install ...` (those lines don't run outside Jupyter)."""
    if path.suffix != ".ipynb":
        return []
    out = []
    for ln in _source(path).splitlines():
        m = re.match(r"# \[gpuflare\] \s*[!%]\s*pip3?\s+install\s+(.*)", ln)
        if m:
            words = (w.strip("'\"") for w in m[1].split("#")[0].split())
            out += [w for w in words if _REQUIREMENT.fullmatch(w)]
    return out


def analyze(entry: str | Path) -> dict:
    """What a script uses: `files` next to it (its own modules, and files it names) and the `imports` from elsewhere."""
    entry = Path(entry).resolve()
    root = entry.parent
    files: set[Path] = set()
    imports: set[str] = set()
    queue, seen = [entry], set()
    while queue:
        path = queue.pop()
        if path in seen:
            continue
        seen.add(path)
        try:
            tree = ast.parse(_source(path))
        except (OSError, SyntaxError, ValueError, KeyError):
            continue
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module] if node.module else [a.name for a in node.names]
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                s = node.value
                if 0 < len(s) < 200 and "\n" not in s and "." in Path(s).name and not Path(s).name.startswith("."):
                    try:
                        f = (root / s).resolve()
                        if f.is_file() and f != entry and root in f.parents:
                            files.add(f.relative_to(root))
                    except (OSError, ValueError):
                        pass
            for name in names:
                top = name.split(".")[0]
                module, package = root / f"{top}.py", root / top
                if module.is_file():
                    queue.append(module)
                    files.add(Path(f"{top}.py"))
                elif top not in DEFAULT_EXCLUDES and package.is_dir() and any(package.glob("*.py")):
                    for rel in iter_files(package):
                        files.add(Path(top) / rel)
                        if rel.suffix == ".py":
                            queue.append(package / rel)
                elif not getattr(node, "level", 0):
                    imports.add(top)
    files.discard(Path(entry.name))
    return {"files": sorted(files), "imports": sorted(imports)}


def size_of(root: str | Path, files: list[Path]) -> int:
    return sum((Path(root) / f).stat().st_size for f in files)


def packages(entry: str | Path, found: dict | None = None) -> tuple[list[str], list[str]]:
    """(pip packages to install, imports nobody knows the package of) for a script without a requirements.txt."""
    found = found or analyze(entry)
    wanted = _pip_lines(Path(entry))
    named = {re.split(r"[\[=<>~!]", w)[0].lower() for w in wanted}
    unknown = []
    for name in found["imports"]:
        if name in sys.stdlib_module_names:
            continue
        pip = PACKAGES.get(name)
        if pip is None:
            if name.lower() not in named:
                unknown.append(name)
        elif pip.lower() not in named:
            wanted.append(pip)
    return sorted(set(wanted)), unknown
