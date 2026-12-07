"""Engine-side logic that needs no Modal account."""
import pytest

from gpuflare import plan, preflight, state
from gpuflare.errors import GpuflareError
from gpuflare.job import Job


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("GPUFLARE_HOME", str(tmp_path / "gf"))


def test_state_ids_lifecycle_and_lookup():
    a = state.add("app-a", ["c1"], "vol", "T4", 1, job="a")
    b = state.add("app-b", ["c2"], "vol", "L4", 1, job="b")
    assert a["id"] != b["id"] and a["state"] == "running"
    assert state.get()["id"] == b["id"]                      # default = latest
    assert state.get(a["id"])["job"] == "a"
    assert [r["id"] for r in state.list_runs()] == [b["id"], a["id"]]  # newest first
    state.update(a["id"], state="done")
    assert state.get(a["id"])["state"] == "done"
    with pytest.raises(GpuflareError) as e:
        state.get("nope")
    assert e.value.code == "unknown_run"


def test_state_no_runs_is_an_error():
    with pytest.raises(GpuflareError) as e:
        state.get()
    assert e.value.code == "no_runs"


def test_cap_seconds_and_containers():
    job = Job(mode="blender", gpu="L40S", count=10, max_cost=5.0, entry="x.blend", frame_start=1, frame_end=1392)
    assert len(plan.frame_ranges(job)) == 10
    cap = plan.cap_seconds(job, 10)
    assert cap == int(5.0 / (10 * plan.rate("L40S")))
    assert cap > 360                                         # covers the 6-minute benchmark chunk
    assert len(plan.frame_ranges(Job(mode="script", entry="a.py", count=4))) == 1


def test_derive_state():
    from gpuflare.engine import derive_state
    assert derive_state(0, 0, 0, 2, "running") == "running"
    assert derive_state(2, 0, 0, 0, "running") == "done"
    assert derive_state(1, 1, 0, 0, "running") == "failed"
    assert derive_state(1, 0, 1, 0, "running") == "capped"
    assert derive_state(1, 0, 0, 1, "cancelled") == "cancelled"


def test_estimate_from_timing_separates_startup_and_projects():
    # container entered 20s after spawn, Blender started 1s later, frames finished 41s, 42.5s, 44s after that
    data = {"entry": 120.0, "blender_start": 121.0, "frames": {"696": 162.0, "697": 163.5, "698": 165.0}}
    est = plan.estimate_from_timing(data, spawned=100.0, gpu="L4",
                                    target={"frames": 1392, "containers": 10, "gpu": "L40S"})
    assert est["accurate"] and est["frames_timed"] == 3 and est["frame"] == 696
    assert est["s_per_frame"] == pytest.approx(1.5)                     # (165 - 162) / 2
    assert est["startup_s"] == pytest.approx(20 + 41 - 1.5)             # cold start + first frame minus one steady frame
    assert est["breakdown"] == {"cold_start_s": pytest.approx(20), "load_and_compile_s": pytest.approx(39.5)}
    p = est["projected"]
    assert p["seconds_per_container"] == pytest.approx(est["startup_s"] + 140 * 1.5)   # ceil(1392/10) = 140 frames each
    assert p["cost_low"] < 10 * p["seconds_per_container"] * plan.rate("L40S") < p["cost_high"]


def test_estimate_from_timing_single_frame_is_flagged():
    data = {"entry": 110.0, "blender_start": 111.0, "frames": {"5": 150.0}}
    est = plan.estimate_from_timing(data, 100.0, "T4", {"frames": 10, "containers": 1, "gpu": "T4"})
    assert est["accurate"] is False
    assert plan.estimate_from_timing({"entry": 1, "blender_start": 1, "frames": {}}, 0, "T4", {})["error"]


def test_preflight_script_syntax_and_missing_files(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text("print('a'\n")
    pf = preflight.preflight(Job(mode="script", entry=str(bad)))
    assert not pf["ok"] and "Syntax error" in pf["errors"][0]
    pf = preflight.preflight(Job(mode="script", entry=str(tmp_path / "nope.py")))
    assert not pf["ok"] and "not found" in pf["errors"][0]
    good = tmp_path / "good.py"
    good.write_text("print(1)\n")
    pf = preflight.preflight(Job(mode="script", entry=str(good), data=str(tmp_path / "nodata")))
    assert not pf["ok"] and "Data folder" in pf["errors"][0]
    pf = preflight.preflight(Job(mode="script", entry=str(good)))
    assert pf["ok"] and pf["detected"]["containers"] == 1


def test_preflight_blender_warnings(tmp_path, monkeypatch):
    f = tmp_path / "s.blend"
    f.write_bytes(b"BLENDER17-01v0502" + b"\0" * 60)
    monkeypatch.setattr(preflight, "blend_info", lambda p: {"unpacked": ["//tex/wood.png"]})
    job = Job(mode="blender", entry=str(f), count=10, frame_start=1, frame_end=30, min_chunk=20, max_cost=5.0)
    pf = preflight.preflight(job)
    assert pf["ok"] and pf["detected"]["blender_version"] == "5.2"
    assert pf["detected"]["containers"] == 1
    text = " ".join(pf["warnings"])
    assert "Using 1 container" in text and "not packed" in text
    monkeypatch.setattr(preflight, "blend_info", lambda p: None)
    assert "Texture check skipped" in " ".join(preflight.preflight(job)["warnings"])


def test_preflight_tiny_cap_warns(tmp_path):
    f = tmp_path / "a.py"
    f.write_text("print(1)\n")
    pf = preflight.preflight(Job(mode="script", entry=str(f), gpu="H100", max_cost=0.05))
    assert any("Spend cap" in w for w in pf["warnings"])


# ---- launch ordering (a fake Modal: nothing is started) ----------------------------------------------------
class _FakeCall:
    def __init__(self, i):
        self.object_id, self.cancelled = f"fc-{i}", False

    def cancel(self):
        self.cancelled = True


def _fake_modal(monkeypatch, on_spawn=lambda: None, on_exit=lambda: None):
    """Replace the Modal pieces execute() touches. on_exit runs while leaving app.run (where Modal may wait on logs)."""
    import contextlib
    from gpuflare import engine
    calls = []

    class Fn:
        def spawn(self, *a):
            on_spawn()
            calls.append(_FakeCall(len(calls)))
            return calls[-1]

    class App:
        app_id, name = "ap-fake", "gpuflare-fake"

        def __init__(self, *a, **k):
            pass

        def function(self, **kw):
            return lambda f: Fn()

        @contextlib.contextmanager
        def run(self, detach=False):
            yield
            on_exit()

    monkeypatch.setattr(engine.modal, "App", App)
    monkeypatch.setattr(engine.modal, "enable_output", contextlib.nullcontext)
    monkeypatch.setattr(engine.modal.Volume, "from_name", staticmethod(lambda *a, **k: object()))
    monkeypatch.setattr(engine, "image", lambda job: None)
    monkeypatch.setattr(engine, "upload", lambda job: "a.py")
    return engine, calls


def _script_job(tmp_path):
    f = tmp_path / "a.py"
    f.write_text("print(1)\n")
    return Job(mode="script", entry=str(f), gpu="T4")


def test_run_is_recorded_before_leaving_app_run(tmp_path, monkeypatch):
    import time
    seen = {}
    engine, _ = _fake_modal(monkeypatch, on_exit=lambda: (time.sleep(0.05), seen.update(state.get())))
    before = time.time()
    run = engine.launch(_script_job(tmp_path))
    # while Modal is still inside app.run, the run is already 'running' with its call ids and a real spawn time
    assert seen["state"] == "running" and seen["calls"] == ["fc-0"]
    assert before <= seen["spawned"] <= before + 0.04 + 1 and run["state"] == "running"


def test_cancel_during_log_wait_reaches_containers(tmp_path, monkeypatch):
    def stop_it():
        state.update(state.get()["id"], state="cancelled")
    engine, calls = _fake_modal(monkeypatch, on_spawn=stop_it)     # cancel lands while spawning
    run = engine.launch(_script_job(tmp_path))
    assert run["state"] == "cancelled" and all(c.cancelled for c in calls)


def test_error_after_spawn_does_not_mark_a_live_run_failed(tmp_path, monkeypatch):
    def boom():
        raise RuntimeError("log stream dropped")
    engine, _ = _fake_modal(monkeypatch, on_exit=boom)
    with pytest.raises(GpuflareError):
        engine.launch(_script_job(tmp_path))
    assert state.get()["state"] == "running" and state.get()["error"] is None
