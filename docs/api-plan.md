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

## 2. Endpoints (JSON, prefix `/api`)

| Method + path | Purpose | Notes |
|---|---|---|
| `GET /doctor` | Modal token, connection, volume | same checks as `gpuflare doctor` plus the free-credit/card reminder text |
| `GET /gpus` | GPU names, $/s, `prices_updated` | from `prices.toml`; UI GPU picker |
| `GET /prompts/{mode}` | the copy-paste AI prompt / checklist | UI "Copy prompt" button |
| `POST /jobs/preflight` | body: `Job`. Returns `{ok, warnings[], errors[], detected}` | no upload, no spend. Detects: Blender version and header, syntax errors in the script, unpacked/missing textures if a local `blender` exists, more than 10 GPUs (Starter cap), min-chunk effects, the spend cap in seconds. `detected` holds e.g. the Blender version and frame count |
| `POST /jobs` | body: `Job`. Starts the run, returns `Run` | 202; upload and launch run in a background task |
| `GET /runs` | list of `Run` | newest first |
| `GET /runs/{id}` | `Run` with live `status` | status fields below |
| `GET /runs/{id}/events` | Server-Sent Events: `status`, `log`, `progress`, `done` | one stream for logs and progress |
| `POST /runs/{id}/cancel` | stop the run | idempotent |
| `POST /runs/{id}/pull` | body: `{dest}`. Downloads results | returns 202 and reports progress through the events stream |
| `POST /runs/{id}/join` | local ffmpeg join (optional) | only after pull; runs on the user's PC, never the cloud |
| `GET /runs/{id}/preview?frame=N` | one frame as an image, for the UI | served from the local cache `.gpuflare/cache/<run_id>/`; if missing, fetched once from the volume on demand. Never serves a partial file: a frame counts only if it is a complete PNG (valid `IEND` footer), otherwise 404 "not ready". Cache holds previews only; full downloads still go through `pull` |

`Job` is the existing `job.toml` model, unchanged. The UI form edits it and the API validates it with the same `Job.validate()`.

`Run`: `{id, job, mode, gpu, count, app_id, started, state, max_cost, timeout_s}`
Live `status`: `{state, containers: {total, done, running, failed}, frames: {done, total} | null, elapsed_s, cost_so_far, cost_includes: ["gpu"] | ["gpu","cpu","mem"]}`

## 3. Files and paths

The UI never uploads files through the API; it sends local paths. In the Tauri app a native file dialog returns real paths. In a plain browser that isn't possible, so the browser dashboard offers a path text box (and a "paste path" helper). The API only accepts paths that exist and are readable on the same machine.

## 4. Local security (important for a local web server)

Any web page the user visits can try to call `http://127.0.0.1:PORT`. So:
- Bind to `127.0.0.1` only, on a random free port.
- Generate a random token at startup. Every request needs `Authorization: Bearer <token>`. `gpuflare ui` opens the browser with the token in the URL fragment (`#token=...`, never sent to the server or logged); Tauri passes it directly.
- **Auth vs streaming (decided):** the browser's `EventSource` cannot send an `Authorization` header, so the UI reads the events stream with `fetch()` streaming (e.g. `@microsoft/fetch-event-source`), which can. No session cookie: a Tauri page served from `tauri.localhost` calling `127.0.0.1` is cross-site, so `SameSite` cookies would be blocked. For the same reason images are never used as direct `<img src>` URLs; the UI fetches previews with the header and shows them as blobs.
- **Origins (decided):** the allowed-origin list is server config (`--allow-origin`, repeatable), never hardcoded. Default is the dashboard's own origin. For Tauri v2 the desktop phase will pass the real values (expected: `http://tauri.localhost` on Windows, `tauri://localhost` on macOS/Linux; verify against the Tauri version we use). No wildcard CORS.
- Never expose the Modal token: the API cannot read or return it. Paths are validated, and `pull` writes only to a folder the user chose.

## 5. Cost estimate (the feature skipped in v0.1)

Estimate before running = number of GPU containers x predicted seconds x GPU rate. The unknown is how long the work takes. Plan:
- **Blender:** a "Test render" button renders the **middle frame** of the range (frame 1 is often a light intro frame) on one cheap GPU (a few cents). It measures two things separately: container startup (image start + file load + shader compile, about 1-2 min) and the render time of the frame itself. The estimate for the real run is `startup + frames_per_chunk x s_per_frame` per container (startup is paid once per container, not once per frame). Show it as a range and label it approximate.
- **Script:** no reliable prediction; show only the cap ("up to $X") and the live meter. After a first run, remember its duration and show it as "last time: N min".
- Store measurements in `.gpuflare/history.json` so repeated jobs improve.

## 6. Packaging the API

- `gpuflare ui` (new CLI command): starts the API on a free port, serves the built React app, opens the browser.
- Dependencies stay optional: `pip install "gpuflare[ui]"` adds `fastapi` and `uvicorn`, so CLI users stay light.
- Tauri later runs `gpuflare serve --port 0 --token <random>` as a sidecar process. Shipping it without requiring the user to have Python means freezing the Python side (PyInstaller or similar); decide at the desktop phase. Rust can later take over the shell and any heavy logic, as you suggested, without changing these endpoints.

## 7. Build order

1. Engine gaps in section 1 (run ids, lifecycle, frame progress, `preflight`, log iterator, error type), with tests that use no Modal.
2. `api.py` with the endpoints and token/origin guard; tests with FastAPI's test client and a fake engine.
3. `gpuflare ui` and a throwaway minimal HTML page to prove the loop (start, watch, cancel, pull).
4. Real React/Tailwind UI from your Figma design.
5. Tauri shell.

## 8. Decisions (settled)

1. **Progress by polling the volume** (not log parsing). Volumes are always created with `version=2` (already true in `engine.py`). Frames may still be mid-write, so progress counts only files that exist and the preview endpoint checks for a complete PNG.
2. **Test render for estimates**: middle frame, startup separated from per-frame time.
3. **Browser dashboard first, Tauri second.**
4. **Optional extras:** `pip install "gpuflare[ui]"`.
5. **Training template after the dashboard.** The API is locked around Blender and script modes; script mode plus `/ckpt` covers basic training meanwhile. This avoids multi-run state and cost roll-up work before the UI exists.
