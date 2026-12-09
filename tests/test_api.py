"""API tests with a fake engine: no Modal, no cost."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from gpuflare import media, state
from gpuflare.api import create_app
from gpuflare.errors import GpuflareError

TOKEN = "t" * 32
ORIGIN = "http://tauri.localhost"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
GOOD_PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 40 + b"\x00\x00\x00\x00IEND\xaeB`\x82"
JOB = {"mode": "script", "entry": "a.py", "gpu": "T4"}


class FakeLogs:
    def __init__(self, lines):
        self.lines, self.closed = lines, False

    def __iter__(self):
        return iter(self.lines)

    def close(self):
        self.closed = True


class FakeEngine:
    def __init__(self):
        self.cancelled = []

    def begin(self, job, kind="run", **extra):
        try:
            job.validate()
        except ValueError as e:
            raise GpuflareError("invalid_job", str(e))
        return state.add("app", [], "vol", job.gpu, 1, state="uploading", kind=kind, job="demo", mode=job.mode,
                         spec={}, timeout=100, max_cost=job.max_cost, start=1, end=4, fps=24, **extra)

    def begin_test(self, job):
        if job.mode != "blender":
            raise GpuflareError("invalid_job", "A test render is only available for Blender jobs.")
        return self.begin(job, kind="test", target={"frames": 4, "containers": 1, "gpu": job.gpu})

    def execute(self, run_id, on_warning=None):
        time.sleep(0.05)
        state.update(run_id, state="running", calls=["c1"], app_id="ap-1")
        time.sleep(0.05)
        state.update(run_id, state="done", finished=time.time())

    def status(self, run):
        return {"state": state.get(run["id"])["state"], "containers": {"total": 1, "done": 0, "running": 0, "failed": 0},
                "frames": None, "elapsed_s": 1.0, "cost_so_far": 0.0, "cost_includes": ["gpu"]}

    def cancel(self, run):
        self.cancelled.append(run["id"])
        return "cancelled"

    def log_lines(self, run):
        return FakeLogs(["hello", "world"])

    def pull(self, run, dest, progress=None, only=None, on_file=None):
        self.pulled_only = only
        for name in ("a.txt", "b.txt"):
            if on_file:
                on_file(name)
        progress(1, 2, 10, 20)
        progress(2, 2, 20, 20)
        return {"dest": dest, "files": 2, "bytes": 20}

    def fetch_frame(self, run, frame, dest):
        if frame != 1:
            return False
        open(dest, "wb").write(GOOD_PNG)
        return True


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("GPUFLARE_HOME", str(tmp_path / "gf"))
    app = create_app(TOKEN, [ORIGIN], engine=FakeEngine())
    with TestClient(app) as c:
        yield c


def wait_state(client, run_id, want, secs=5):
    end = time.time() + secs
    while time.time() < end:
        r = client.get(f"/api/runs/{run_id}", headers=AUTH).json()
        if r["state"] == want:
            return r
        time.sleep(0.05)
    raise AssertionError(f"run never reached {want}: {r['state']}")


def events(client, url):
    out = []
    with client.stream("GET", url, headers=AUTH) as r:
        assert r.status_code == 200
        ev = None
        for line in r.iter_lines():
            if line.startswith("event: "):
                ev = line[7:]
            elif line.startswith("data: "):
                out.append((ev, json.loads(line[6:])))
    return out


# ---- auth / CORS -------------------------------------------------------------------------------------------
def test_auth_required_and_origin_checked(client):
    assert client.get("/api/gpus").status_code == 401
    assert client.get("/api/gpus", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/gpus", headers=AUTH).status_code == 200
    assert client.get("/api/gpus", headers={**AUTH, "Origin": "http://evil.example"}).status_code == 403
    assert client.get("/api/gpus", headers={**AUTH, "Origin": ORIGIN}).status_code == 200


def test_cors_preflight_passes_without_auth(client):
    r = client.options("/api/jobs", headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST",
                                              "Access-Control-Request-Headers": "authorization,content-type"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == ORIGIN
    assert "authorization" in r.headers["access-control-allow-headers"].lower()
    bad = client.options("/api/jobs", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"})
    assert bad.status_code == 400                            # CORS middleware refuses unknown origins


# ---- setup endpoints ---------------------------------------------------------------------------------------
def test_gpus_and_prompts(client):
    g = client.get("/api/gpus", headers=AUTH).json()
    assert g["cost_includes"] == ["gpu"] and any(x["name"] == "L40S" for x in g["gpus"])
    assert "/data" in client.get("/api/prompts/script", headers=AUTH).json()["text"]
    assert client.get("/api/prompts/nope", headers=AUTH).status_code == 404


def test_preflight_endpoint(client, tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("print(\n")
    r = client.post("/api/jobs/preflight", headers=AUTH, json={"mode": "script", "entry": str(bad)}).json()
    assert r["ok"] is False and "Syntax error" in r["errors"][0]


# ---- jobs / runs -------------------------------------------------------------------------------------------
def test_start_job_returns_202_uploading_then_completes(client):
    r = client.post("/api/jobs", headers=AUTH, json=JOB)
    assert r.status_code == 202
    run = r.json()
    assert run["state"] == "uploading" and run["error"] is None and "calls" not in run
    wait_state(client, run["id"], "done")
    assert [x["id"] for x in client.get("/api/runs", headers=AUTH).json()] == [run["id"]]


def test_invalid_job_is_422_with_error_code(client):
    r = client.post("/api/jobs", headers=AUTH, json={**JOB, "count": 0})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_job"
    assert client.post("/api/jobs", headers=AUTH, json={"mode": "script"}).status_code == 422   # entry missing


def test_test_render_only_for_blender(client):
    r = client.post("/api/jobs/test-render", headers=AUTH, json=JOB)
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_job"
    r = client.post("/api/jobs/test-render", headers=AUTH, json={"mode": "blender", "entry": "s.blend", "gpu": "L40S"})
    assert r.status_code == 202 and r.json()["kind"] == "test" and r.json()["gpu"] == "L40S"


def test_unknown_run_is_404(client):
    r = client.get("/api/runs/zzz", headers=AUTH)
    assert r.status_code == 404 and r.json()["error"]["code"] == "unknown_run"


def test_cancel(client):
    run = client.post("/api/jobs", headers=AUTH, json=JOB).json()
    assert client.post(f"/api/runs/{run['id']}/cancel", headers=AUTH).json() == {"state": "cancelled"}


# ---- events ------------------------------------------------------------------------------------------------
def test_run_events_end_with_done(client):
    run = client.post("/api/jobs", headers=AUTH, json=JOB).json()
    wait_state(client, run["id"], "done")
    ev = events(client, f"/api/runs/{run['id']}/events")
    names = [e for e, _ in ev]
    assert names[0] == "status" and names[-1] == "done"
    assert ev[-1][1] == {"state": "done", "error": None}
    # the run was already over when we subscribed: its logs are still replayed before 'done'
    assert [d["line"] for e, d in ev if e == "log"] == ["hello", "world"]


def test_uploading_run_stream_waits_instead_of_ending(client):
    run = state.add("app", [], "vol", "T4", 1, state="uploading", kind="run", job="d", mode="script", spec={},
                    timeout=100, max_cost=1, start=1, end=1, fps=24)
    import threading
    threading.Timer(0.8, lambda: state.update(run["id"], state="done", finished=time.time())).start()
    ev = events(client, f"/api/runs/{run['id']}/events")
    states = [d["state"] for e, d in ev if e == "status"]
    assert states[0] == "uploading" and ev[-1][0] == "done"   # did not end at the first 'uploading' poll


# ---- pull / join / preview ---------------------------------------------------------------------------------
def test_pull_has_its_own_stream_after_done(client, tmp_path):
    run = client.post("/api/jobs", headers=AUTH, json=JOB).json()
    wait_state(client, run["id"], "done")
    r = client.post(f"/api/runs/{run['id']}/pull", headers=AUTH, json={"dest": str(tmp_path / "out")})
    assert r.status_code == 202 and r.json()["pull_id"]
    ev = events(client, f"/api/runs/{run['id']}/pull/events")
    assert ev[-1][0] == "pull_done" and ev[-1][1]["dest"] == str(tmp_path / "out")
    assert any(e == "pull_progress" and d["files_total"] == 2 for e, d in ev)
    assert client.get(f"/api/runs/{run['id']}", headers=AUTH).json()["pulled_to"] == str(tmp_path / "out")


def test_join_requires_pull(client):
    run = client.post("/api/jobs", headers=AUTH, json=JOB).json()
    wait_state(client, run["id"], "done")
    r = client.post(f"/api/runs/{run['id']}/join", headers=AUTH)
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_pulled"


def test_preview_caches_and_never_serves_partial(client, tmp_path):
    run = client.post("/api/jobs", headers=AUTH, json=JOB).json()
    wait_state(client, run["id"], "done")
    r = client.get(f"/api/runs/{run['id']}/preview?frame=1", headers=AUTH)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content == GOOD_PNG
    cached = tmp_path / "gf" / "cache" / run["id"] / "frame_0001.png"
    assert cached.exists()
    cached.write_bytes(GOOD_PNG[:30])                       # a half-written cache file must not be served
    again = client.get(f"/api/runs/{run['id']}/preview?frame=1", headers=AUTH)
    assert again.status_code == 200 and again.content == GOOD_PNG   # re-fetched, not the partial
    miss = client.get(f"/api/runs/{run['id']}/preview?frame=2", headers=AUTH)
    assert miss.status_code == 404 and miss.json()["error"]["code"] == "frame_not_ready"


def test_png_complete(tmp_path):
    f = tmp_path / "a.png"
    f.write_bytes(GOOD_PNG)
    assert media.png_complete(f)
    f.write_bytes(GOOD_PNG[:-1])
    assert not media.png_complete(f)
    f.write_bytes(b"not a png at all, just some text padding.......")
    assert not media.png_complete(f)
    assert not media.png_complete(tmp_path / "missing.png")


# ---- dashboard page ----------------------------------------------------------------------------------------
def test_ui_page_served_without_auth_and_without_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("GPUFLARE_HOME", str(tmp_path / "gf"))
    with TestClient(create_app(TOKEN, [ORIGIN], engine=FakeEngine(), ui=True)) as c:
        r = c.get("/")
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]
        assert TOKEN not in r.text                                   # the token only ever travels in the URL fragment
        assert "default-src 'self'" in r.headers["content-security-policy"]
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
        assert r.headers["cache-control"] == "no-store"
        assert "<script>" not in r.text and "src=\"/assets/" in r.text        # no inline script: the CSP forbids it
        assert "script-src 'self'" in r.headers["content-security-policy"] and "unsafe-inline" not in r.headers["content-security-policy"].split("style-src")[0]
        js = next(l for l in r.text.split('"') if l.startswith("/assets/") and l.endswith(".js"))
        a = c.get(js)                                                # the hashed bundle is public too (it holds no secret)
        assert a.status_code == 200 and TOKEN not in a.text
        assert c.get("/api/runs").status_code == 401                 # the page is public, the API is not


def test_no_page_unless_ui_enabled(client):
    assert client.get("/").status_code == 404
