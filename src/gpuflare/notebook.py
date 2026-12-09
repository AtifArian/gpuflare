"""ipynb -> py. Magics and shell lines are commented out (plain nbconvert leaves get_ipython() calls that crash)."""
import json
from pathlib import Path


KEEP_BODY = {"time", "timeit", "capture", "prun", "debug"}


def ipynb_to_py(path: str | Path) -> tuple[str, int]:
    nb = json.loads(Path(path).read_text(encoding="utf-8"))
    out, skipped = [], 0
    for cell in nb.get("cells", []):
        if cell.get("cell_type") != "code":
            continue
        src = cell["source"]
        lines = src.splitlines() if isinstance(src, str) else "".join(src).splitlines()
        if lines and lines[0].lstrip().startswith("%%"):
            words = lines[0].lstrip()[2:].split()
            if words and words[0] in KEEP_BODY:  # timing/capture wrapper around plain Python: keep the code
                lines = ["# [gpuflare] " + lines[0]] + lines[1:]
                skipped += 1
            else:  # %%bash, %%writefile, ...: body is not Python, drop it
                skipped += len(lines)
                out.append("# [gpuflare] skipped non-Python cell magic cell")
                continue
        for ln in lines:
            if ln.lstrip().startswith(("%", "!")):
                skipped += 1
                ln = "# [gpuflare] " + ln
            out.append(ln)
        out.append("")
    # Jupyter provides display(); plain Python doesn't (a notebook importing it from IPython still gets the real one)
    code = "\n".join(out).replace("../input/", "/kaggle/input/")       # older Kaggle notebooks use the relative path
    return "display = print\n" + code + "\n", skipped
