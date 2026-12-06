from __future__ import annotations

import sys
from pathlib import Path

import typer

from . import doctor as _doctor, state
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


def _latest() -> dict:
    r = state.latest()
    if not r:
        typer.echo("No runs yet. Use: gpuflare run job.toml"); raise typer.Exit(1)
    return r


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
        j.data = ask(q.path("Data folder (blank for none)", default="", validate=lambda t: not t or Path(t).is_dir() or "folder not found"))
        j.requirements = ask(q.path("requirements.txt (blank for none)", default="", validate=lambda t: not t or Path(t).is_file() or "file not found"))
    j.gpu = ask(q.select("GPU", choices=GPUS, default="L40S" if blender else "L4"))
    j.count = num("How many GPUs (parallel chunks)", "10", int) if blender else 1
    j.max_cost = num("Max spend in USD (jobs are stopped on Modal's side at this cap, approx.)", "5", float)
    j.validate(); dump(j, out)
    typer.echo(f"Saved {out}. Run it with: gpuflare run {out}")


@app.command()
def run(job_file: str = typer.Argument("job.toml"), max_cost: float = typer.Option(None, "--max-cost")):
    """Upload inputs and start the job (returns immediately)."""
    _need_modal()
    from . import engine
    j = load(job_file)
    if max_cost:
        j.max_cost = max_cost
    if j.count > 10:
        typer.echo("note: Modal's Starter plan allows ~10 GPUs at once; extra chunks will queue.")
    r = engine.launch(j)
    typer.echo(f"Started {len(r['calls'])} container(s) on {j.gpu}. Cap {r['timeout']}s each (max ${j.max_cost}).")
    typer.echo("Check: gpuflare status | gpuflare logs | gpuflare cancel | gpuflare pull")


@app.command()
def status():
    """Progress and approximate GPU cost so far."""
    _need_modal()
    from . import engine
    s = engine.status(_latest())
    cost = f"~${s['cost']:.2f} so far (GPU only, approx.)" if s["cost"] is not None else "finished"
    typer.echo(f"{s['done']}/{s['total']} done, {s['running']} running, {s['failed']} failed, {s['elapsed']/60:.1f} min, {cost}")


@app.command()
def logs():
    """Stream logs of the latest run."""
    import subprocess
    subprocess.run([sys.executable, "-m", "modal", "app", "logs", _latest()["app_id"]])


@app.command()
def cancel():
    """Stop the latest run."""
    _need_modal()
    from . import engine
    engine.cancel(_latest()); typer.echo("Cancelled.")


@app.command()
def pull(dest: str = typer.Argument("gpuflare-out")):
    """Download results; for renders, optionally join frames into a video LOCALLY."""
    _need_modal()
    from . import engine, join
    r = _latest()
    Path(dest).mkdir(parents=True, exist_ok=True)
    engine.pull(r, dest)
    typer.echo(f"Downloaded to {dest}")
    if r["mode"] == "blender" and typer.confirm("Join frames into an mp4 on this PC (uses your CPU, no cloud cost)?", default=False):
        frames = next(Path(dest).rglob("frame_*.png"), None)
        if frames is None:
            typer.echo("No frames found."); return
        typer.echo(f"Wrote {join.join_local(frames.parent, r['start'], r['fps'], Path(dest) / (r['job'] + '.mp4'))}")
