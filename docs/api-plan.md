# gpuflare local API: plan (v0.2 draft)

Goal: one local HTTP API that the browser dashboard and the later Tauri desktop app both use. The CLI keeps working and shares the same engine.

```
React/Tailwind UI (browser now, Tauri window later)
        |  HTTP + SSE on 127.0.0.1
 FastAPI app  (gpuflare/api.py, thin)
        |
 engine.py / state.py / blend.py / notebook.py   (existing, no UI knowledge)
        |
 Modal
```

The API adds no new job logic. Anything the UI needs that the engine lacks gets added to the engine, so the CLI gains it too.

## 1. Gaps in today's engine (do these first)

| Gap | Today | Needed |
|---|---|---|
| Run identity | `state.latest()` only | each run gets an `id` (short uuid); `state.get(id)`, `state.list()`; CLI gets `--run ID` (default latest) |
| Run lifecycle | launched / done / failed, derived on each call | stored `state`: `uploading`, `running`, `done`, `failed`, `cancelled`, `capped` (killed by the spend cap) |
| Per-frame progress | none (only containers done/total) | poll `vol.listdir(<job>/frames)` every few seconds: progress = frames present / total. Simpler and more robust than parsing logs |
| Pre-run check | `upload()` does a syntax check inline | a `preflight(job)` function returning warnings (below) without uploading or spending |
| Cost model | GPU-seconds x rate, GPU only | **Decision:** stay GPU-only. We cannot measure container CPU/memory usage, so guessing would mislead. The API returns `cost_includes: ["gpu"]` and the UI labels it "GPU only" |
| Logs | `modal app logs` subprocess, output to the terminal | an iterator that yields lines, so CLI prints them and the API streams them |
| Errors | `SystemExit` / typer exits | engine raises a `GpuflareError(code, message)`; CLI prints it, API returns it as JSON |
| Failure before containers exist | `launch()` creates the run record only after upload and spawn, so an upload or preflight failure leaves no record to show | create the run record first (`state: uploading`), then upload, then spawn; on any `GpuflareError` set `state: failed` and store `error` (see `Run`) |
| Pull progress | `modal volume get` subprocess, no progress | in-process download: `listdir(recursive=True)` for names and sizes, then `read_file_into_fileobj` per file, reporting files and bytes done |
| Test-render measurement | none | the container records per-frame timings (section 5) and the engine turns them into `startup_s` and `s_per_frame` |

Status: all rows are built. The first six (ids, lifecycle, frame progress, preflight, logs, errors) are in commit `aef4f12`; record-first launch, in-process pull and the test-render measurement came with `api.py`.

Also built with the API: a finished run's event stream replays its logs before `done` (a fast run can end before the log reader attaches), and `state.get(<unknown id>)` always answers `unknown_run`.

## 2. Endpoints (JSON, prefix `/api`)

| Method + path | Purpose | Notes |
|---|---|---|
| `GET /doctor` | Modal token, connection, volume | same checks as `gpuflare doctor` plus the free-credit/card reminder text |
| `GET /gpus` | GPU names, $/s, `prices_updated` | from `prices.toml`; UI GPU picker |
| `GET /prompts/{mode}` | the copy-paste AI prompt / checklist | UI "Copy prompt" button |
| `POST /jobs/preflight` | body: `Job`. Returns `{ok, warnings[], errors[], detected}` | no upload, no spend. Detects: Blender version and header, syntax errors in the script, unpacked/missing textures if a local `blender` exists, more than 10 GPUs (Starter cap), min-chunk effects, the spend cap in seconds. `detected` holds e.g. the Blender version and frame count |
| `POST /jobs` | body: `Job`. Starts the run, returns `Run` | 202 with `state: uploading`; upload and launch run in a background worker thread and update the run record |
| `POST /jobs/test-render` | body: `Job` (Blender only). Starts a test render, returns a `Run` with `kind: "test"` | uses **the GPU the user selected in the `Job`** (`gpu` field), forced to 1 container. Per-frame speed differs a lot between GPUs, so a test on a cheaper GPU would give a wrong estimate for the real one. Renders the middle frame and the next one (section 5), and costs a few cents. Result appears as `run.estimate` and is saved to `.gpuflare/history.json`. Rejected with 400 for script jobs |
| `GET /runs` | list of `Run` | newest first |
| `GET /runs/{id}` | `Run` with live `status` | status fields below |
| `GET /runs/{id}/events` | Server-Sent Events: `status`, `log`, `progress`, `done` | the run's own stream (cloud side). It **ends after the `done` event**, which carries the final state and `error`. Opening it on an already finished run sends one `status` plus `done` and closes |
| `POST /runs/{id}/cancel` | stop the run | idempotent; a run that already ended keeps its real state (as the CLI does) |
| `POST /runs/{id}/pull` | body: `{dest}`. Starts the download, returns 202 `{pull_id}` | pull is a separate operation with its own stream, so it can start long after the run's `done` event, or after an app restart |
| `GET /runs/{id}/pull/events` | Server-Sent Events: `pull_progress {files_done, files_total, bytes_done, bytes_total}`, `pull_done {dest}`, `pull_error {code, message}` | ends after `pull_done` or `pull_error`. A new subscriber gets the latest `pull_progress` immediately |
| `POST /runs/{id}/join` | local ffmpeg join (optional) | only after pull; runs on the user's PC, never the cloud |
| `GET /runs/{id}/preview?frame=N` | one frame as an image, for the UI | served from the local cache `.gpuflare/cache/<run_id>/`; if missing, fetched once from the volume on demand. Never serves a partial file: a frame counts only if it is a complete PNG (valid `IEND` footer), otherwise 404 "not ready". Cache holds previews only; full downloads still go through `pull` |

`Job` is the existing `job.toml` model, unchanged. The UI form edits it and the API validates it with the same `Job.validate()`.

`Run`: `{id, job, mode, kind, gpu, count, app_id, started, finished, state, max_cost, timeout_s, error, estimate}`
- `kind`: `"run"` or `"test"` (a test render, section 5).
- `error`: `null`, or `{code, message}` when `state` is `failed`. Launch failures (preflight, upload, Modal errors) use the `GpuflareError` code and message. A container that fails inside Modal gets `{code: "container_failed", message}` with a hint to open the logs, and `{code: "capped"}` when the spend-cap timeout killed it. The UI shows `error.message` in the run card instead of a bare "failed".
- `estimate`: only on `kind: "test"` runs once done: `{startup_s, s_per_frame, frame, gpu}`.
Live `status`: `{state, containers: {total, done, running, failed}, frames: {done, total} | null, elapsed_s, cost_so_far, cost_includes: ["gpu"] | ["gpu","cpu","mem"]}`

## 3. Files and paths

The UI never uploads files through the API; it sends local paths. In the Tauri app a native file dialog returns real paths. In a plain browser that isn't possible, so the browser dashboard offers a path text box (and a "paste path" helper). The API only accepts paths that exist and are readable on the same machine.

## 4. Local security (important for a local web server)

Any web page the user visits can try to call `http://127.0.0.1:PORT`. So:
- Bind to `127.0.0.1` only, on a random free port.
- Generate a random token at startup. Every request needs `Authorization: Bearer <token>`. `gpuflare ui` opens the browser with the token in the URL fragment (`#token=...`, never sent to the server or logged); Tauri passes it directly.
- **Auth vs streaming (decided):** the browser's `EventSource` cannot send an `Authorization` header, so the UI reads the events stream with `fetch()` streaming (e.g. `@microsoft/fetch-event-source`), which can. No session cookie: a Tauri page served from `tauri.localhost` calling `127.0.0.1` is cross-site, so `SameSite` cookies would be blocked. For the same reason images are never used as direct `<img src>` URLs; the UI fetches previews with the header and shows them as blobs.
- **Origins (decided):** the allowed-origin list is server config (`--allow-origin`, repeatable), never hardcoded. Default is the dashboard's own origin. For Tauri v2 the desktop phase will pass the real values (expected: `http://tauri.localhost` on Windows, `tauri://localhost` on macOS/Linux; verify against the Tauri version we use). No wildcard CORS.
- **Auth as a dependency, not middleware (decided):** token checking is a FastAPI `Depends(require_token)` on the API router. A browser's CORS preflight is an `OPTIONS` request that carries no `Authorization` header; if auth were middleware it would answer 401 and every cross-origin call (the Tauri case) would fail. `CORSMiddleware` is the outermost layer with `allow_headers=["Authorization", "Content-Type"]` and answers preflights itself, and only real requests reach the auth dependency. Unauthenticated routes: none except `OPTIONS`.
- Never expose the Modal token: the API cannot read or return it. Paths are validated, and `pull` writes only to a folder the user chose.

## 5. Cost estimate (the feature skipped in v0.1)

Estimate before running = number of GPU containers x predicted seconds x GPU rate. The unknown is how long the work takes. Plan:
- **Blender:** a "Test render" button (`POST /jobs/test-render`) renders **two consecutive frames from the middle of the range** (frame 1 is often a light intro frame) on **the GPU the user selected**, 1 container, a few cents. Two frames, because the first frame also pays shader compile and cache warm-up, so only the second one shows the steady per-frame time. **As built (changed from the first draft):** Volume modification times only have 1-second resolution, which made a 0.9 s frame read as exactly `1.0`. So the container itself watches the output folder (every 50 ms) and writes `timing.json` with sub-second first-seen times; no log parsing. The test renders **3** consecutive frames: frame 1 pays warm-up, and `s_per_frame = (t_last - t_first) / (n - 1)`. `startup_s` = cold container start (spawn to function entry) + (Blender launch to first frame done, minus one steady frame). The result carries a `breakdown` of `cold_start_s` and `load_and_compile_s`, because startup varied a lot between two live test runs (43 s and 163 s), so a single estimate is a guide, not a promise. The estimate for the real run is `startup_s + frames_per_chunk x s_per_frame` per container (startup is paid once per container, not once per frame). If the range has only one frame, the test renders that one and is flagged "less accurate". Show the result as a range and label it approximate.
- **Script:** no reliable prediction; show only the cap ("up to $X") and the live meter. After a first run, remember its duration and show it as "last time: N min".
- Store measurements in `.gpuflare/history.json` so repeated jobs improve.

## 6. Packaging the API

- `gpuflare ui` (new CLI command): starts the API on a free port, serves the built React app, opens the browser.
- Dependencies stay optional: `pip install "gpuflare[ui]"` adds `fastapi` and `uvicorn`, so CLI users stay light.
- **Sidecar contract (decided):** Tauri runs `gpuflare serve --port 0 --allow-origin <origin> ...` as a child process.
  - **Token:** passed in the environment variable `GPUFLARE_TOKEN`, never on the command line, because arguments are visible to other processes. `serve` refuses to start without it. (`gpuflare ui`, the browser mode, generates its own token and puts it in the URL fragment.)
  - **Port:** `serve` binds the socket itself first (port 0 = any free port) and hands that socket to uvicorn, so there is no race between choosing a port and using it.
  - **Ready line:** as its first output on **stdout** it prints exactly one JSON line and flushes it immediately: `{"event":"ready","port":54321,"version":"0.1.0"}`. Everything else (uvicorn and app logs) goes to **stderr**, so Tauri can read the first stdout line without parsing noise. The token is never printed.
  - **Lifetime:** `serve` exits when its stdin closes, so it cannot outlive the app if Tauri crashes.
  - Shipping it without requiring the user to have Python means freezing the Python side (PyInstaller or similar); decide at the desktop phase. Rust can later take over the shell and any heavy logic, as you suggested, without changing these endpoints.

## 6b. Async rules (do not block the event loop)

Modal calls, the local Blender check, `ffmpeg`, file hashing and uploads are all blocking. The API must stay responsive while they run (cancel and events must work during an upload).
- Endpoints that call blocking engine functions are plain `def` handlers (FastAPI runs them in its threadpool), or wrap the call in `await anyio.to_thread.run_sync(...)`. Never call them directly inside an `async def`.
- Long operations (`POST /jobs`, `test-render`, `pull`, `join`) are not done inside the request. The request creates the record, hands the work to a bounded worker thread pool, and returns 202. Progress and results are written to the run record and published to subscribers.
- Event streams: the blocking sources (`engine.log_lines`, volume polling) run in a thread and push into an `asyncio.Queue` via `loop.call_soon_threadsafe`; the SSE generator awaits the queue. Polling uses `await asyncio.sleep` between thread calls, never `time.sleep` in the loop. A disconnected client cancels its generator, which terminates the `modal app logs` subprocess.
- Each blocking call that can hang (Modal network, local Blender) has a timeout, and failures become a `GpuflareError`.

## 7. Build order

1. Engine gaps in section 1 (run ids, lifecycle, frame progress, `preflight`, log iterator, error type), with tests that use no Modal.
2. `api.py` with the endpoints and token/origin guard; tests with FastAPI's test client and a fake engine.
3. `gpuflare ui` and a throwaway minimal HTML page to prove the loop (start, watch, cancel, pull). **Done:** `gpuflare ui` serves `src/gpuflare/web/index.html` at `/` (public, no secret in it, strict CSP); the token arrives in the URL fragment, is cleared from the address bar at once and kept only in memory. Checked live in a browser: setup, free check, run, status, log replay, pull, frame preview (fetched with the header and shown as a blob) and the Blender-mode toggle. Not yet exercised live from the page: the Test render, Join and Cancel buttons (their endpoints were checked through the API).
4. Real React/Tailwind UI from your Figma design.
5. Tauri shell.

## 8. Decisions (settled)

1. **Progress by polling the volume** (not log parsing). Volumes are always created with `version=2` (already true in `engine.py`). Frames may still be mid-write, so progress counts only files that exist and the preview endpoint checks for a complete PNG.
2. **Test render for estimates**: two consecutive middle frames on the user's selected GPU, startup separated from per-frame time.
3. **Browser dashboard first, Tauri second.**
4. **Optional extras:** `pip install "gpuflare[ui]"`.
5. **Training template after the dashboard.** The API is locked around Blender and script modes; script mode plus `/ckpt` covers basic training meanwhile. This avoids multi-run state and cost roll-up work before the UI exists.
