"""Local HTTP API (FastAPI). Thin: all job logic lives in engine/state/preflight.

Rules (see docs/api-plan.md): token auth is a Depends() so CORS preflights pass; blocking Modal/Blender
calls never run on the event loop; long work runs in a worker pool and is reported through the run record.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable, Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from . import __version__, account, chunks, doctor as _doctor, estimate as _estimate, fsbrowse, media, plan, settings, state, storage
from .errors import GpuflareError
from .job import Job, from_toml, to_toml
from .preflight import inspect as _inspect, preflight as _preflight

_STATUS = {"unknown_run": 404, "no_runs": 404, "no_logs": 409, "nothing_to_pull": 409, "invalid_job": 422,
           "preflight": 422, "not_pulled": 409, "frame_not_ready": 404, "bad_mode": 404, "invalid_setting": 422,
           "run_active": 409, "fs_unreadable": 404, "no_spec": 409, "volume_unavailable": 502, "delete_failed": 502, "bad_toml": 422}
PUBLIC_RUN_FIELDS = ("id", "job", "mode", "kind", "gpu", "count", "app_id", "started", "finished", "state",
                     "max_cost", "timeout", "error", "estimate", "warnings", "pulled_to", "join", "spec", "origin",
                     "cost", "spawned", "target", "start", "end", "fps")


class PullRequest(BaseModel):
    dest: str
    files: list[str] | None = None      # None = everything that is missing


class InspectRequest(BaseModel):
    mode: str
    entry: str


class EstimateRequest(BaseModel):
    mode: str
    entry: str
    frame_start: int = 1
    frame_end: int = 1
    count: int = 1
    min_chunk: int = 20


class TomlText(BaseModel):
    toml: str


class JoinRequest(BaseModel):
    fps: int | None = None
    dest: str = ""                      # the job's download folder; defaults to where it was pulled
    where: Literal["pc", "cloud"] = "pc"


class SwitchRequest(BaseModel):
    name: str


def _open_folder(path: str) -> None:
    """Show a folder in the system file manager (this API only ever listens on this computer)."""
    import os, subprocess, sys
    if sys.platform == "win32":
        os.startfile(path)                        # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def run_view(run: dict) -> dict:
    v = {k: run.get(k) for k in PUBLIC_RUN_FIELDS}
    v["timeout_s"] = v.pop("timeout")
    return v


WEB = Path(__file__).parent / "web"
# The Vite build is all external, hashed files: no inline script at all. Style attributes (React inline styles) need
# 'unsafe-inline' for styles only. Fonts and icons are bundled, so nothing is loaded from another site.
UI_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
          "img-src 'self' blob: data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def create_app(token: str, allow_origins: list[str], engine=None, on_startup: Callable[[], None] | None = None,
               workers: int = 4, ui: bool = False) -> FastAPI:
    if engine is None:
        from . import engine as _engine
        engine = _engine
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="gpuflare-worker")
    pulls: dict[str, dict] = {}          # run id -> latest pull state {id, state, progress, done, dest, error}
    joining: set[str] = set()            # run ids with a join thread in this process
    joining_lock = threading.Lock()

    @asynccontextmanager
    async def lifespan(_app):
        if on_startup:
            on_startup()
        yield
        pool.shutdown(wait=False, cancel_futures=True)
        account.stop_login_process()

    app = FastAPI(title="gpuflare", version=__version__, lifespan=lifespan)
    # Outermost: CORS answers OPTIONS preflights itself (no Authorization header on a preflight).
    app.add_middleware(CORSMiddleware, allow_origins=allow_origins, allow_methods=["*"],
                       allow_headers=["Authorization", "Content-Type"])

    @app.exception_handler(GpuflareError)
    async def _gf_error(_req, e: GpuflareError):
        return JSONResponse({"error": {"code": e.code, "message": e.message}}, status_code=_STATUS.get(e.code, 400))

    def require_token(authorization: str | None = Header(default=None), origin: str | None = Header(default=None)):
        supplied = authorization[7:] if authorization and authorization.lower().startswith("bearer ") else ""
        if not hmac.compare_digest(supplied.encode(), token.encode()):
            raise HTTPException(401, "Missing or wrong token")
        if origin is not None and origin not in allow_origins:
            raise HTTPException(403, "Origin not allowed")
        _doctor.sync_login()        # the dashboard runs for hours; follow sign-ins and switches made meanwhile

    api = APIRouter(prefix="/api", dependencies=[Depends(require_token)])

    def _guard(fn, *args):
        """Worker body: engine errors are already written onto the run record, so just swallow them."""
        try:
            fn(*args)
        except Exception:
            pass

    # ---- setup ---------------------------------------------------------------------------------------------
    @api.get("/doctor")
    def doctor():
        return _doctor.report(settings.load()["output_folder"])

    @api.get("/gpus")
    def gpus():
        return {"prices_updated": plan.PRICES_UPDATED, "cost_includes": plan.COST_INCLUDES,
                "gpus": [{"name": n, "usd_per_second": r, "usd_per_hour": r * 3600, "vram_gb": plan.VRAM_GB.get(n),
                          "rel_speed": plan.REL_SPEED.get(n)} for n, r in plan.PRICES.items()]}

    @api.get("/about")
    def about():
        import platform
        return {"version": __version__, "python": platform.python_version(), "platform": platform.system(),
                "home": str(state._file().parent.resolve())}

    @api.get("/fs")
    def fs_list(path: str = "", exts: str = "", dirs_only: bool = False):
        wanted = [e.strip().lower() for e in exts.split(",") if e.strip()]
        return fsbrowse.list_dir(path, wanted or None, dirs_only)

    @api.get("/settings")
    def settings_get():
        return settings.load()

    @api.put("/settings")
    def settings_put(patch: dict):
        return settings.update(patch)

    @api.post("/settings/reset")
    def settings_reset():
        return settings.reset()

    @api.get("/account")
    def account_get():
        return account.info()

    @api.post("/account/login")
    def account_login():
        return account.start_login()

    @api.post("/account/login/cancel")
    def account_login_cancel():
        return account.cancel_login()

    @api.post("/account/switch")
    def account_switch(body: SwitchRequest):
        return account.switch(body.name)

    @api.get("/stats")
    def stats():
        now = time.time()
        lt = time.localtime(now)
        month_start = time.mktime((lt.tm_year, lt.tm_mon, 1, 0, 0, 0, 0, 0, -1))
        spend, live = 0.0, 0
        for r in state.list_runs():
            if r["state"] in ("running", "uploading"):
                live += 1
                if r.get("spawned"):            # still running: GPU time so far, capped at the run's timeout
                    spend += r.get("count", 1) * min(now - r["spawned"], r.get("timeout", 0)) * plan.rate(r["gpu"])
            elif r["started"] >= month_start:
                spend += r.get("cost") or 0.0
        return {"live": live, "month_spend": spend, "month": time.strftime("%B %Y", lt), "cost_includes": plan.COST_INCLUDES}

    @api.get("/storage")
    def storage_get():
        return {"cache": storage.cache_info(), "volume": storage.volume_report()}

    @api.delete("/storage/volume/{job}")
    def storage_delete(job: str):
        storage.delete_job(job)
        return {"deleted": job}

    @api.post("/storage/cache/clear")
    def storage_clear():
        storage.cache_clear()
        return storage.cache_info()

    @api.get("/prompts/{mode}")
    def prompts(mode: str):
        f = Path(__file__).parent / "prompts" / f"{mode}.md"
        if mode not in ("script", "blender") or not f.is_file():
            raise GpuflareError("bad_mode", f"No prompt for mode {mode!r}.")
        return {"mode": mode, "text": f.read_text(encoding="utf-8")}

    # ---- jobs ----------------------------------------------------------------------------------------------
    @api.post("/inspect")
    def inspect_file(body: InspectRequest):
        return _inspect(body.mode, body.entry)

    @api.post("/jobs/estimate")
    def jobs_estimate(body: EstimateRequest):
        if body.mode == "blender":
            frames = max(body.frame_end - body.frame_start + 1, 1)
            containers = len(chunks.split_frames(body.frame_start, body.frame_end, body.count, body.min_chunk))
            return _estimate.blender_table(body.entry, frames, containers) | {"frames": frames, "containers": containers}
        return _estimate.script_table(body.entry)

    @api.post("/jobs/toml")
    def jobs_to_toml(job: Job):
        try:
            job.validate()
        except ValueError as e:
            raise GpuflareError("invalid_job", str(e)) from e
        return {"toml": to_toml(job)}

    @api.post("/jobs/parse")
    def jobs_from_toml(body: TomlText):
        try:
            return asdict(from_toml(body.toml))
        except (ValueError, TypeError) as e:
            raise GpuflareError("bad_toml", f"Not a valid job file: {e}") from e

    @api.post("/jobs/preflight")
    def jobs_preflight(job: Job):
        return _preflight(job)

    @api.post("/jobs", status_code=202)
    def jobs_start(job: Job):
        run = engine.begin(job)
        pool.submit(_guard, engine.execute, run["id"])
        return run_view(run)

    @api.post("/jobs/test-render", status_code=202)
    def jobs_test(job: Job):
        run = engine.begin_test(job)
        pool.submit(_guard, engine.execute, run["id"])
        return run_view(run)

    # ---- runs ----------------------------------------------------------------------------------------------
    @api.get("/runs")
    def runs_list():
        days = settings.load()["history_days"]       # older runs are hidden from the list, never deleted
        cutoff = 0 if days == "all" else time.time() - int(days) * 86400
        runs = [r for r in state.list_runs() if r["started"] >= cutoff]
        for r in runs:
            if (r.get("join") or {}).get("state") == "running":
                _watch_join(r)                       # picks up a join left over from before a restart
        fresh = {r["id"]: r for r in state.list_runs()}       # a stale join may just have been marked as failed
        return [run_view(fresh.get(r["id"], r)) for r in runs]

    @api.post("/runs/{run_id}/repeat", status_code=202)
    def run_repeat(run_id: str):
        run = state.get(run_id)
        if run.get("kind") == "test" and run.get("origin"):
            new = engine.begin_test(Job(**run["origin"]))
        elif run.get("spec"):
            new = engine.begin(Job(**{**run["spec"], "project": ""}))      # send what the code uses, as New job does
        else:
            raise GpuflareError("no_spec", "This run was made by an older version and can't be repeated.")
        pool.submit(_guard, engine.execute, new["id"])
        return run_view(new)

    @api.get("/runs/{run_id}/files")
    def run_files(run_id: str, dest: str = ""):
        res = engine.run_files(state.get(run_id), state.under_home(dest) if dest else None)
        return {**res, "pulling": pulls.get(run_id, {}).get("state") == "running"}

    @api.post("/runs/{run_id}/open-folder")
    def run_open_folder(run_id: str):
        folder = state.get(run_id).get("pulled_to")
        if not folder or not Path(folder).is_dir():
            raise GpuflareError("not_pulled", "Download the results first, then open the folder.")
        _open_folder(folder)
        return {"opened": folder}

    @api.get("/runs/{run_id}")
    def run_get(run_id: str):
        run = state.get(run_id)
        st = engine.status(run)
        return {**run_view(state.get(run_id)), "status": st}

    @api.post("/runs/{run_id}/cancel")
    def run_cancel(run_id: str):
        return {"state": engine.cancel(state.get(run_id))}

    @api.get("/runs/{run_id}/events")
    async def run_events(run_id: str, request: Request):
        run = await asyncio.to_thread(state.get, run_id)
        return StreamingResponse(_run_stream(run, request), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    async def _run_stream(run: dict, request: Request):
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()
        logs = None                      # started once the run has a Modal app and is running
        pump_thread = None
        last = None
        last_poll = last_ping = 0.0

        def start_logs(cur: dict):
            nonlocal logs, pump_thread
            try:
                stream = engine.log_lines(cur)
            except GpuflareError:
                return
            logs = stream

            def pump():                  # blocking subprocess read, off the event loop
                try:
                    for line in stream:
                        loop.call_soon_threadsafe(queue.put_nowait, line)
                except Exception:
                    pass
            pump_thread = threading.Thread(target=pump, daemon=True)
            pump_thread.start()

        try:
            while True:
                if await request.is_disconnected():
                    return
                while not queue.empty():
                    yield _sse("log", {"line": queue.get_nowait()})
                now = time.monotonic()
                if now - last_poll >= 3.0 or last is None:
                    last_poll = now
                    cur = await asyncio.to_thread(state.get, run["id"])
                    if logs is None and cur.get("app_id") and cur["state"] == "running":
                        start_logs(cur)
                    st = await asyncio.to_thread(engine.status, cur)
                    if st != last:
                        yield _sse("status", st)
                        if st.get("frames"):
                            yield _sse("progress", st["frames"])
                        last = st
                    if st["state"] in state.FINAL:          # 'uploading' is not final: keep waiting
                        cur = await asyncio.to_thread(state.get, run["id"])
                        if logs is None and cur.get("app_id"):   # fast run: it ended before logs attached; replay them
                            start_logs(cur)
                        if pump_thread is not None:              # a stopped app's log stream ends by itself; wait for it
                            await asyncio.to_thread(pump_thread.join, 8)
                            await asyncio.sleep(0.1)             # let queued call_soon_threadsafe callbacks land
                        while not queue.empty():
                            yield _sse("log", {"line": queue.get_nowait()})
                        yield _sse("done", {"state": st["state"], "error": cur.get("error")})
                        return
                if now - last_ping >= 15.0:
                    last_ping = now
                    yield ": ping\n\n"
                await asyncio.sleep(0.3)
        finally:
            if logs is not None:
                logs.close()

    # ---- pull / join / preview -----------------------------------------------------------------------------
    def _pull_worker(run: dict, dest: str, files: list[str] | None, ps: dict):
        def progress(fd, ft, bd, bt):
            ps["progress"] = {"files_done": fd, "files_total": ft, "bytes_done": bd, "bytes_total": bt}
        try:
            res = engine.pull(run, dest, progress, only=files, on_file=ps["done"].append)
            state.update(run["id"], pulled_to=res["dest"])
            ps.update(state="done", dest=res["dest"])
        except GpuflareError as e:
            ps.update(state="error", error={"code": e.code, "message": e.message})
        except Exception as e:
            ps.update(state="error", error={"code": "pull_failed", "message": str(e)})

    @api.post("/runs/{run_id}/pull", status_code=202)
    def pull_start(run_id: str, body: PullRequest):
        run = state.get(run_id)
        cur = pulls.get(run_id)
        if cur and cur["state"] == "running":
            return {"pull_id": cur["id"]}
        ps = {"id": uuid.uuid4().hex[:8], "state": "running", "progress": None, "done": [], "dest": None, "error": None}
        pulls[run_id] = ps
        pool.submit(_pull_worker, run, state.under_home(body.dest), body.files, ps)
        return {"pull_id": ps["id"]}

    @api.get("/runs/{run_id}/pull/events")
    async def pull_events(run_id: str, request: Request):
        state.get(run_id)

        async def stream():
            last, sent = None, 0
            while True:
                if await request.is_disconnected():
                    return
                ps = pulls.get(run_id)
                if ps is None:
                    yield _sse("pull_error", {"code": "not_pulled", "message": "No pull has been started for this run."})
                    return
                snap = json.dumps([ps["state"], ps["progress"]])
                if snap != last and ps["progress"]:
                    new = ps["done"][sent:]
                    sent += len(new)
                    yield _sse("pull_progress", {**ps["progress"], "new": new})
                    last = snap
                if ps["state"] == "done":
                    yield _sse("pull_done", {"dest": ps["dest"]})
                    return
                if ps["state"] == "error":
                    yield _sse("pull_error", ps["error"])
                    return
                await asyncio.sleep(0.5)
        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    def _watch_join(run: dict) -> None:
        """Make sure a thread is looking after a join marked 'running'. A cloud join survives a restart of
        gpuflare (Modal still has it); a join on this computer does not."""
        run_id = run["id"]
        with joining_lock:
            if run_id in joining:
                return
            j = state.get(run_id).get("join") or {}     # read again: `run` may be older than a join that just ended
            if j.get("state") != "running":
                return
            if not j.get("call"):
                state.update(run_id, join={**j, "state": "error", "error": "gpuflare was closed during the join. Start it again."})
                return
            joining.add(run_id)
        _spawn_join(run_id, lambda: engine.finish_cloud_join(run, j["call"], j["dest"]))

    def _spawn_join(run_id: str, work) -> None:
        """Run a join on its own thread (it can take minutes) and record how it ended."""
        def body():
            try:
                out = work()
                state.update(run_id, join={**state.get(run_id)["join"], "state": "done", "output": str(out), "error": None})
            except Exception as e:
                state.update(run_id, join={**state.get(run_id)["join"], "state": "error", "output": None, "error": str(e)})
            finally:
                joining.discard(run_id)
        threading.Thread(target=body, daemon=True).start()

    @api.post("/runs/{run_id}/join", status_code=202)
    def join_start(run_id: str, body: JoinRequest | None = None):
        from . import join as _join
        body = body or JoinRequest()
        run = state.get(run_id)
        dest = body.dest or (str(Path(run["pulled_to"]).parent) if run.get("pulled_to") else "")
        if not dest and body.where == "pc":
            raise GpuflareError("not_pulled", "Download the results first (pull), then join.")
        if run["mode"] != "blender" or run.get("kind") == "test":
            raise GpuflareError("invalid_job", "Only rendered frames can be joined into a video.")
        fps = body.fps or run["fps"]
        if not 1 <= fps <= 240:
            raise GpuflareError("invalid_job", "fps must be between 1 and 240.")
        if not dest:
            raise GpuflareError("invalid_job", "Choose a download folder for the video.")
        folder = Path(state.under_home(dest))

        with joining_lock:
            if run_id in joining:
                return {"state": "running"}
            joining.add(run_id)
        job = {"state": "running", "where": body.where, "dest": str(folder), "call": None, "output": None, "error": None}
        state.update(run_id, join=job)

        def on_pc():
            return _join.join_local(folder / (run.get("frames_dir") or "frames"), run["start"], fps, folder / f"{run['job']}.mp4",
                                    run.get("end"), run["state"] == "done")

        def on_modal():
            call = engine.start_cloud_join(run, fps)
            state.update(run_id, join={**job, "call": call})
            return engine.finish_cloud_join(run, call, folder)

        _spawn_join(run_id, on_modal if body.where == "cloud" else on_pc)
        return {"state": "running"}

    @api.get("/runs/{run_id}/preview")
    def preview(run_id: str, frame: int = Query(ge=0)):
        run = state.get(run_id)
        cache = Path(state._file().parent) / "cache" / run_id
        cache.mkdir(parents=True, exist_ok=True)
        f = cache / f"frame_{frame:04d}.png"
        if not media.png_complete(f):
            f.unlink(missing_ok=True)
            pulled = Path(run.get("pulled_to") or "") / f"frame_{frame:04d}.png"
            if run.get("pulled_to") and media.png_complete(pulled):
                f = pulled
            elif not engine.fetch_frame(run, frame, f):
                raise GpuflareError("frame_not_ready", f"Frame {frame} is not ready yet.")
        return FileResponse(f, media_type="image/png")

    app.include_router(api)
    if ui:
        from fastapi.staticfiles import StaticFiles
        page = (WEB / "index.html").read_text(encoding="utf-8")     # static, holds no secret: the token arrives in the URL fragment
        app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")   # hashed JS/CSS/fonts, public like the page

        @app.get("/", include_in_schema=False)
        def index():
            return HTMLResponse(page, headers={"Content-Security-Policy": UI_CSP, "X-Content-Type-Options": "nosniff",
                                               "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    return app


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"
