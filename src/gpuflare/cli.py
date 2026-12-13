from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import typer

from . import datasets, doctor as _doctor, state
from .errors import GpuflareError
from .job import Job, dump, load

for _s in (sys.stdout, sys.stderr):  # Modal prints check marks; Windows cp1252 consoles crash on them
    if hasattr(_s, "reconfigure"):
        _s.reconfigure(encoding="utf-8", errors="replace")

app = typer.Typer(add_completion=False, help="Run Blender renders and GPU scripts on Modal GPUs.")
GPUS = ["T4", "L4", "A10", "L40S", "A100", "H100", "H200", "B200"]


def _need_modal():
    bad = [m for ok, m in _doctor.check(online=False) if not ok]
    if bad:
        typer.echo(bad[0]); raise typer.Exit(1)


RUN = typer.Option(None, "--run", "-r", help="Run id (default: the latest run). See `gpuflare runs`.")


def main():
    """Entry point: user-facing errors print one clean line instead of a traceback."""
    try:
        app()
    except GpuflareError as e:
        typer.echo(f"Error: {e.message}", err=True)
        sys.exit(1)


@app.command()
def login():
    """Sign in to Modal in your browser (the same as `modal setup`)."""
    import subprocess
    raise typer.Exit(subprocess.run([sys.executable, "-m", "modal", "setup"],
                                    env={**os.environ, "PYTHONIOENCODING": "utf-8"}).returncode)


@app.command()
def doctor():
    """Check that Modal is set up."""
    ok_all = True
    for ok, msg in _doctor.check():
        typer.echo(("OK   " if ok else "FAIL ") + msg); ok_all &= ok
    typer.echo("\nFirst time? Modal's free Starter plan includes $30 of compute per month. You need to add a\n"
               "payment method (card) in your Modal workspace billing settings to run GPU jobs, and it is\n"
               "wise to set a spending limit there too. Usage beyond the free $30 is billed.")
    raise typer.Exit(0 if ok_all else 1)


@app.command()
def serve(port: int = typer.Option(0, help="0 = pick a free port"),
          allow_origin: list[str] = typer.Option(None, "--allow-origin", help="Extra allowed browser origin (repeatable)")):
    """Run the local API. Token: environment variable GPUFLARE_TOKEN."""
    from .server import serve as _serve
    _serve(port=port, allow_origins=allow_origin or [])


@app.command()
def ui(port: int = typer.Option(0, help="0 = pick a free port"),
       no_browser: bool = typer.Option(False, "--no-browser", help="Print the URL instead of opening the browser")):
    """Open the local dashboard in your browser."""
    from .server import serve as _serve            # no sign-in check here: the dashboard is where you sign in
    _serve(port=port, ui=True, open_browser=not no_browser)


@app.command()
def prompt(mode: str = typer.Argument("script", help="script | blender")):
    """Print the copy-paste AI prompt / checklist for a mode."""
    typer.echo((Path(__file__).parent / "prompts" / f"{mode}.md").read_text(encoding="utf-8"))


@app.command()
def new(out: str = "job.toml"):
    """Interactive wizard that writes job.toml."""
    import questionary as q
    if not sys.stdin.isatty():
        typer.echo("`new` is interactive; edit job.toml by hand in non-interactive shells."); raise typer.Exit(1)

    def ask(question):  # Ctrl-C / Esc -> exit quietly
        v = question.ask()
        if v is None:
            raise typer.Exit(1)
        return v

    def num(msg, default, cast):
        def ok(t):
            try:
                return cast(t) > 0
            except ValueError:
                return False
        return cast(ask(q.text(msg, default=default, validate=lambda t: ok(t) or "enter a positive number")))

    what = ask(q.select("What do you want to do?", choices=["Render a Blender file", "Run a Python script / Kaggle notebook"]))
    blender = what.startswith("Render")
    j = Job(mode="blender" if blender else "script")
    j.entry = ask(q.path("Path to your " + (".blend file" if blender else ".py or .ipynb (tip: `gpuflare prompt script` helps adapt it)"),
                         validate=lambda t: Path(t).is_file() or "file not found"))
    if blender:
        j.frame_start = num("First frame", "1", int)
        j.frame_end = num("Last frame", "250", int)
    else:
        j.data = ask(q.path("Data folder or Kaggle dataset link (blank for none)", default="",
                            validate=lambda t: not t or Path(t).is_dir() or bool(datasets.kaggle_handle(t))
                            or datasets.kaggle_problem(t) or "folder not found"))
        j.requirements = ask(q.path("requirements.txt (blank for none)", default="", validate=lambda t: not t or Path(t).is_file() or "file not found"))
    j.gpu = ask(q.select("GPU", choices=GPUS, default="L40S" if blender else "L4"))
    j.count = num("How many GPUs? Few for short renders, more for long ones (each takes 1-2 min to start)", "", int) if blender else 1
    j.max_cost = num("Max spend in USD (jobs are stopped on Modal's side at this cap, approx.)", "5", float)
    j.validate(); dump(j, out)
    typer.echo(f"Saved {out}. Run it with: gpuflare run {out}")


def _print_preflight(pf: dict) -> None:
    for w in pf["warnings"]:
        typer.echo(f"warning: {w}")
    for e in pf["errors"]:
        typer.echo(f"error: {e}")


@app.command()
def check(job_file: str = typer.Argument("job.toml")):
    """Free pre-run check (no upload, no cost): file, Blender version, textures, script syntax, spend cap."""
    from .preflight import preflight
    pf = preflight(load(job_file))
    _print_preflight(pf)
    d = pf["detected"]
    if d:
        typer.echo("detected: " + ", ".join(f"{k}={v}" for k, v in d.items()))
    typer.echo("OK" if pf["ok"] else "Not ready")
    raise typer.Exit(0 if pf["ok"] else 1)


@app.command()
def run(job_file: str = typer.Argument("job.toml"), max_cost: float = typer.Option(None, "--max-cost")):
    """Check, upload inputs and start the job (returns immediately)."""
    _need_modal()
    from . import engine
    j = load(job_file)
    if max_cost:
        j.max_cost = max_cost
    r = engine.launch(j, on_warning=lambda w: typer.echo(f"warning: {w}"))
    typer.echo(f"Started run {r['id']}: {len(r['calls'])} container(s) on {j.gpu}. Cap {r['timeout']}s each (max ${j.max_cost}).")
    typer.echo("Check: gpuflare status | gpuflare logs | gpuflare cancel | gpuflare pull")


@app.command()
def runs():
    """List your runs, newest first."""
    for r in state.list_runs():
        typer.echo(f"{r['id']}  {r['state']:<9} {r['mode']:<7} {r['gpu']:<5} {time.strftime('%Y-%m-%d %H:%M', time.localtime(r['started']))}  {r['job']}")


@app.command()
def status(run_id: str = RUN):
    """Progress and approximate GPU cost so far."""
    _need_modal()
    from . import engine
    r = state.get(run_id)
    s = engine.status(r)
    c = s["containers"]
    frames = f", frames {s['frames']['done']}/{s['frames']['total']}" if s["frames"] and s["frames"]["done"] is not None else ""
    cost = f"~${s['cost_so_far']:.2f} so far (GPU only, approx.)" if s["state"] == "running" else "finished"
    typer.echo(f"{r['id']} {s['state']}: {c['done']}/{c['total']} done, {c['running']} running, {c['failed']} failed{frames}, "
               f"{s['elapsed_s']/60:.1f} min, {cost}")


@app.command()
def logs(run_id: str = RUN):
    """Stream logs of a run."""
    from . import engine
    for line in engine.log_lines(state.get(run_id)):
        typer.echo(line)


@app.command()
def cancel(run_id: str = RUN):
    """Stop a run."""
    _need_modal()
    from . import engine
    st = engine.cancel(state.get(run_id))
    typer.echo("Cancelled." if st == "cancelled" else f"Nothing to cancel: the run already ended ({st}).")


@app.command()
def pull(dest: str = typer.Argument("", help="Folder to save into (default: gpuflare-out in your user folder). "
                                             "Each job gets its own folder inside it."), run_id: str = RUN):
    """Download results; for renders, optionally join frames into a video LOCALLY."""
    _need_modal()
    from . import engine, join
    r = state.get(run_id)
    # one folder per job, as in the dashboard, so two jobs' model.pt or frames never meet
    folder = Path(dest or state.under_home("gpuflare-out")).expanduser().resolve() / r["job"]
    last = []

    def show(done, total, bytes_done, bytes_total):
        if not last or done == total or done % 25 == 0:
            typer.echo(f"  {done}/{total} files ({bytes_done / 1e6:.0f}/{bytes_total / 1e6:.0f} MB)")
            last[:] = [done]

    res = engine.pull(r, folder, progress=show)
    state.update(r["id"], pulled_to=res["dest"])
    typer.echo(f"Downloaded {res['files']} file(s) to {res['dest']}")
    if r["mode"] == "blender" and typer.confirm("Join frames into an mp4 on this PC (uses your CPU, no cloud cost)?", default=False):
        try:
            out = join.join_local(res["dest"], r["start"], r["fps"], folder / (r["job"] + ".mp4"),
                                  r.get("end"), r["state"] == "done")
        except RuntimeError as e:
            typer.echo(str(e)); raise typer.Exit(1)
        typer.echo(f"Wrote {out}")
