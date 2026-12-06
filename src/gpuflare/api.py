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
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from . import __version__, doctor as _doctor, media, plan, state
from .errors import GpuflareError
from .job import Job
from .preflight import preflight as _preflight

_STATUS = {"unknown_run": 404, "no_runs": 404, "no_logs": 409, "nothing_to_pull": 409, "invalid_job": 422,
           "preflight": 422, "not_pulled": 409, "frame_not_ready": 404, "bad_mode": 404}
PUBLIC_RUN_FIELDS = ("id", "job", "mode", "kind", "gpu", "count", "app_id", "started", "finished", "state",
                     "max_cost", "timeout", "error", "estimate", "warnings", "pulled_to", "join")


class PullRequest(BaseModel):
    dest: str


def run_view(run: dict) -> dict:
    v = {k: run.get(k) for k in PUBLIC_RUN_FIELDS}
    v["timeout_s"] = v.pop("timeout")
    return v


WEB = Path(__file__).parent / "web"
# The throwaway page uses inline script/style; the real Vite build will use hashed files and a stricter policy.
UI_CSP = ("default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' blob:; "
          "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def create_app(token: str, allow_origins: list[str], engine=None, on_startup: Callable[[], None] | None = None,
               workers: int = 4, ui: bool = False) -> FastAPI:
    if engine is None:
        from . import engine as _engine
        engine = _engine
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="gpuflare-worker")
    pulls: dict[str, dict] = {}          # run id -> latest pull state {id, state, progress, dest, error}

    @asynccontextmanager
    async def lifespan(_app):
        if on_startup:
            on_startup()
        yield
        pool.shutdown(wait=False, cancel_futures=True)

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
        return {"checks": [{"ok": ok, "message": m} for ok, m in _doctor.check()],
                "note": "Modal's free Starter plan includes $30 of compute per month. Add a payment method in your "
                        "Modal workspace billing settings to run GPU jobs, and set a spending limit there too."}

    @api.get("/gpus")
    def gpus():
        return {"prices_updated": plan.PRICES_UPDATED, "cost_includes": plan.COST_INCLUDES,
                "gpus": [{"name": n, "usd_per_second": r} for n, r in plan.PRICES.items()]}

    @api.get("/prompts/{mode}")
    def prompts(mode: str):
        f = Path(__file__).parent / "prompts" / f"{mode}.md"
        if mode not in ("script", "blender") or not f.is_file():
            raise GpuflareError("bad_mode", f"No prompt for mode {mode!r}.")
        return {"mode": mode, "text": f.read_text(encoding="utf-8")}

    # ---- jobs ----------------------------------------------------------------------------------------------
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
        return [run_view(r) for r in state.list_runs()]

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
    def _pull_worker(run: dict, dest: str, ps: dict):
        def progress(fd, ft, bd, bt):
            ps["progress"] = {"files_done": fd, "files_total": ft, "bytes_done": bd, "bytes_total": bt}
        try:
            res = engine.pull(run, dest, progress)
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
        ps = {"id": uuid.uuid4().hex[:8], "state": "running", "progress": None, "dest": None, "error": None}
        pulls[run_id] = ps
        pool.submit(_pull_worker, run, body.dest, ps)
        return {"pull_id": ps["id"]}

    @api.get("/runs/{run_id}/pull/events")
    async def pull_events(run_id: str, request: Request):
        state.get(run_id)

        async def stream():
            last = None
            while True:
                if await request.is_disconnected():
                    return
                ps = pulls.get(run_id)
                if ps is None:
                    yield _sse("pull_error", {"code": "not_pulled", "message": "No pull has been started for this run."})
                    return
                snap = json.dumps([ps["state"], ps["progress"]])
                if snap != last and ps["progress"]:
                    yield _sse("pull_progress", ps["progress"])
                    last = snap
                if ps["state"] == "done":
                    yield _sse("pull_done", {"dest": ps["dest"]})
                    return
                if ps["state"] == "error":
                    yield _sse("pull_error", ps["error"])
                    return
                await asyncio.sleep(0.5)
        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @api.post("/runs/{run_id}/join", status_code=202)
    def join_start(run_id: str):
        from . import join as _join
        run = state.get(run_id)
        if not run.get("pulled_to"):
            raise GpuflareError("not_pulled", "Download the results first (pull), then join.")
        if run["mode"] != "blender":
            raise GpuflareError("invalid_job", "Only rendered frames can be joined into a video.")

        def work():
            try:
                out = _join.join_local(run["pulled_to"], run["start"], run["fps"],
                                       Path(run["pulled_to"]).parent / f"{run['job']}.mp4")
                state.update(run_id, join={"state": "done", "output": str(out), "error": None})
            except Exception as e:
                state.update(run_id, join={"state": "error", "output": None, "error": str(e)})
        state.update(run_id, join={"state": "running", "output": None, "error": None})
        pool.submit(work)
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
        page = (WEB / "index.html").read_text(encoding="utf-8")     # static, holds no secret: the token arrives in the URL fragment

        @app.get("/", include_in_schema=False)
        def index():
            return HTMLResponse(page, headers={"Content-Security-Policy": UI_CSP, "X-Content-Type-Options": "nosniff",
                                               "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    return app


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"
