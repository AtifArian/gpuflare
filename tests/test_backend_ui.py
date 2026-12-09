"""Backend pieces added for the real UI (settings, history/estimates, inspect, projects, storage, account). No Modal."""
import json
import time

import pytest
from fastapi.testclient import TestClient

from gpuflare import estimate, history, preflight, projects, settings, state
from gpuflare.api import create_app
from gpuflare.errors import GpuflareError
from gpuflare.job import Job, from_toml, to_toml
from test_api import AUTH, ORIGIN, TOKEN, FakeEngine


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("GPUFLARE_HOME", str(tmp_path / "gf"))


# ---- settings ----------------------------------------------------------------------------------------------
def test_settings_defaults_update_and_reset():
    assert settings.load()["default_cap"] == 5.0
    s = settings.update({"theme": "dark", "notify": {"sound": True}, "gpu_limit": 50})
    assert s["theme"] == "dark" and s["notify"] == {"done": True, "fail": True, "cap80": True, "sound": True}
    assert settings.load()["gpu_limit"] == 50                              # persisted
    assert settings.reset()["theme"] == "system"


@pytest.mark.parametrize("bad", [{"theme": "neon"}, {"nope": 1}, {"text_scale": 3}, {"default_cap": "5"},
                                 {"motion": "yes"}, {"notify": {"typo": True}}, {"history_days": "7"}, {"gpu_limit": True}])
def test_settings_reject_bad_values(bad):
    with pytest.raises(GpuflareError) as e:
        settings.update(bad)
    assert e.value.code == "invalid_setting"
    assert settings.load() == settings.DEFAULTS                            # a rejected update changes nothing


def test_corrupt_settings_file_falls_back_to_defaults(tmp_path):
    f = settings._file()
    f.parent.mkdir(parents=True)
    f.write_text("{not json")
    assert settings.load() == settings.DEFAULTS


# ---- project folder ----------------------------------------------------------------------------------------
def test_project_files_respect_gitignore_and_defaults(tmp_path):
    p = tmp_path / "proj"
    for rel in ["train.py", "util.py", "sub/model.py", "data.csv", "build/out.bin", "__pycache__/x.pyc", ".git/config",
                "notes/keep.txt", "notes/skip.log"]:
        (p / rel).parent.mkdir(parents=True, exist_ok=True)
        (p / rel).write_text("x")
    (p / ".gitignore").write_text("# comment\n*.csv\nbuild/\n*.log\n")
    got = sorted(f.as_posix() for f in projects.iter_files(p))
    assert got == [".gitignore", "notes/keep.txt", "sub/model.py", "train.py", "util.py"]
    assert projects.summarize(p)["files"] == 5


# ---- estimates ---------------------------------------------------------------------------------------------
def test_estimate_without_measurement_gives_prices_and_ranking_but_no_times(tmp_path):
    scene = tmp_path / "s.blend"
    scene.write_bytes(b"BLENDER17-01v0502")
    t = estimate.blender_table(str(scene), frames=1392, containers=10)
    assert t["baseline"] is None
    row = {r["name"]: r for r in t["rows"]}
    assert row["T4"]["usd_per_hour"] == pytest.approx(0.54, abs=0.01) and row["L40S"]["vram_gb"] == 48
    assert all(r["minutes"] is None and r["source"] is None for r in t["rows"])      # nothing invented
    assert "A100" not in row                                                        # alias hidden
    assert t["rank"]["fast"] in ("B300",) and t["rank"]["cost"] in row


def test_estimate_uses_measurement_then_scales_to_other_gpus(tmp_path):
    scene = tmp_path / "s.blend"
    scene.write_bytes(b"BLENDER17-01v0502")
    history.record(history.scene_key(scene), "frame", "L4", s_per_frame=1.0, startup_s=60.0)
    t = estimate.blender_table(str(scene), frames=1000, containers=10)
    row = {r["name"]: r for r in t["rows"]}
    assert row["L4"]["source"] == "measured" and row["L4"]["s_per_frame"] == 1.0
    assert row["L4"]["minutes"] == pytest.approx((60 + 100 * 1.0) / 60)
    assert row["T4"]["source"] == "scaled" and row["T4"]["s_per_frame"] == pytest.approx(1.8)    # T4 is 1.8x slower than L4
    assert row["L40S"]["s_per_frame"] == pytest.approx(0.5)
    spread = lambda r: (r["cost_high"] - r["cost_low"]) / (r["cost_high"] + r["cost_low"])      # noqa: E731
    assert spread(row["T4"]) > spread(row["L4"])                                                   # a guess has a wider range
    assert t["baseline"] == {"gpu": "L4", "source": "test"}


def test_script_estimate_scales_an_earlier_run(tmp_path):
    f = tmp_path / "train.py"
    f.write_text("print(1)\n")
    assert all(r["minutes"] is None for r in estimate.script_table(str(f))["rows"])
    history.record(history.scene_key(f), "script", "A100-80GB", duration_s=1200.0)
    row = {r["name"]: r for r in estimate.script_table(str(f))["rows"]}
    assert row["A100-80GB"]["minutes"] == pytest.approx(20) and row["A100-80GB"]["source"] == "measured"
    assert row["H100"]["minutes"] < 20 and row["T4"]["minutes"] > 20


def test_history_key_changes_when_the_file_changes(tmp_path):
    f = tmp_path / "a.blend"
    f.write_bytes(b"1")
    k1 = history.scene_key(f)
    f.write_bytes(b"22")
    assert history.scene_key(f) != k1


# ---- inspect / preflight -----------------------------------------------------------------------------------
def test_inspect_script_finds_requirements_and_folder(tmp_path):
    (tmp_path / "train.py").write_text("print(1)\n")
    (tmp_path / "util.py").write_text("x = 1\n")
    (tmp_path / "requirements.txt").write_text("numpy\n")
    r = preflight.inspect("script", str(tmp_path / "train.py"))
    assert r["ok"] and r["python"] == "3.11" and r["requirements"].endswith("requirements.txt")
    assert not r["notebook"] and r["sends"] == [] and r["packages"] == []     # util.py is not imported: not sent


def test_inspect_reports_problems_without_raising(tmp_path):
    assert not preflight.inspect("script", str(tmp_path / "missing.py"))["ok"]
    bad = tmp_path / "bad.py"
    bad.write_text("print(\n")
    r = preflight.inspect("script", str(bad))
    assert not r["ok"] and "Syntax error" in r["errors"][0]


def test_inspect_blender_summarises_the_scene(tmp_path, monkeypatch):
    f = tmp_path / "s.blend"
    f.write_bytes(b"BLENDER17-01v0502" + b"\0" * 60)
    info = {"engine": "BLENDER_EEVEE_NEXT", "res_x": 1080, "res_y": 1920, "res_pct": 100, "frame_start": 1,
            "frame_end": 1392, "fps": 24, "unpacked": []}
    monkeypatch.setattr(preflight, "blend_info", lambda p: info)
    r = preflight.inspect("blender", str(f))
    assert r["ok"] and r["blender_version"] == "5.2" and r["engine"] == "Eevee" and r["resolution"] == [1080, 1920]
    assert (r["frame_start"], r["frame_end"], r["fps"]) == (1, 1392, 24) and r["unpacked"] == []
    monkeypatch.setattr(preflight, "blend_info", lambda p: None)
    r = preflight.inspect("blender", str(f))
    assert r["ok"] and r["scene_checked"] is False and r["warnings"]


def test_preflight_project_rules(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "train.py").write_text("print(1)\n")
    outside = tmp_path / "other.py"
    outside.write_text("print(1)\n")
    ok = preflight.preflight(Job(mode="script", entry=str(proj / "train.py"), project=str(proj)))
    assert ok["ok"]
    bad = preflight.preflight(Job(mode="script", entry=str(outside), project=str(proj)))
    assert not bad["ok"] and "inside the project folder" in bad["errors"][0]
    assert not preflight.preflight(Job(mode="script", entry=str(proj / "train.py"), project=str(tmp_path / "no")))["ok"]
    with pytest.raises(ValueError):
        Job(mode="blender", entry="a.blend", project="x").validate()


def test_job_toml_roundtrip_and_errors():
    j = Job(mode="script", entry=r"C:\p\train.py", project=r"C:\p", gpu="T4", max_cost=1.5)
    assert from_toml(to_toml(j)).project == "C:/p"
    with pytest.raises(ValueError):
        from_toml('entry = "a.py"\nbogus = 1\n')


# ---- API ---------------------------------------------------------------------------------------------------
class UiEngine(FakeEngine):
    def run_files(self, run, dest=None):
        return {"count": 1, "bytes": 5, "folder": dest, "files": [{"path": "out.txt", "size": 5, "local": False}]}


@pytest.fixture
def client():
    with TestClient(create_app(TOKEN, [ORIGIN], engine=UiEngine())) as c:
        yield c


def test_settings_endpoints(client):
    assert client.get("/api/settings", headers=AUTH).json()["theme"] == "system"
    assert client.put("/api/settings", headers=AUTH, json={"theme": "dark"}).json()["theme"] == "dark"
    r = client.put("/api/settings", headers=AUTH, json={"theme": "neon"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_setting"
    assert client.post("/api/settings/reset", headers=AUTH).json()["theme"] == "system"


def test_gpus_endpoint_has_memory_price_and_speed(client):
    g = {x["name"]: x for x in client.get("/api/gpus", headers=AUTH).json()["gpus"]}
    assert g["L40S"]["vram_gb"] == 48 and g["L40S"]["usd_per_hour"] > 1 and g["L40S"]["rel_speed"] == 3.6


def test_inspect_and_estimate_endpoints(client, tmp_path):
    f = tmp_path / "t.py"
    f.write_text("print(1)\n")
    r = client.post("/api/inspect", headers=AUTH, json={"mode": "script", "entry": str(f)}).json()
    assert r["ok"] and r["python"] == "3.11"
    e = client.post("/api/jobs/estimate", headers=AUTH, json={"mode": "script", "entry": str(f)}).json()
    assert e["kind"] == "script" and len(e["rows"]) >= 10
    scene = tmp_path / "s.blend"
    scene.write_bytes(b"BLENDER17-01v0502")
    e = client.post("/api/jobs/estimate", headers=AUTH,
                    json={"mode": "blender", "entry": str(scene), "frame_start": 1, "frame_end": 1392, "count": 10}).json()
    assert e["frames"] == 1392 and e["containers"] == 10 and e["rank"]["cost"]


def test_job_toml_endpoints(client):
    job = {"mode": "script", "entry": "a.py", "gpu": "T4"}
    t = client.post("/api/jobs/toml", headers=AUTH, json=job).json()["toml"]
    assert 'entry = "a.py"' in t
    assert client.post("/api/jobs/parse", headers=AUTH, json={"toml": t}).json()["gpu"] == "T4"
    bad = client.post("/api/jobs/parse", headers=AUTH, json={"toml": 'zzz = 1\nentry = "a.py"'})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "bad_toml"
    assert client.post("/api/jobs/toml", headers=AUTH, json={**job, "count": 0}).status_code == 422


def test_stats_sums_this_months_finished_cost_only(client):
    now = time.time()
    state.add("a", ["c"], "v", "T4", 1, state="done", cost=1.25, job="x", mode="script", spec={}, timeout=9)
    old = state.add("b", ["c"], "v", "T4", 1, state="done", cost=100.0, job="y", mode="script", spec={}, timeout=9)
    state.update(old["id"], started=now - 90 * 86400)
    state.add("c", ["c"], "v", "T4", 1, state="running", job="z", mode="script", spec={}, timeout=9)
    s = client.get("/api/stats", headers=AUTH).json()
    assert s["live"] == 1 and s["month_spend"] == pytest.approx(1.25) and s["cost_includes"] == ["gpu"]


def test_run_list_hides_old_runs_per_history_setting(client):
    old = state.add("a", [], "v", "T4", 1, state="done", job="x", mode="script", spec={}, timeout=9)
    state.update(old["id"], started=time.time() - 40 * 86400)
    state.add("b", [], "v", "T4", 1, state="done", job="y", mode="script", spec={}, timeout=9)
    client.put("/api/settings", headers=AUTH, json={"history_days": "30"})
    assert len(client.get("/api/runs", headers=AUTH).json()) == 1
    client.put("/api/settings", headers=AUTH, json={"history_days": "all"})
    assert len(client.get("/api/runs", headers=AUTH).json()) == 2             # hidden, not deleted


def test_repeat_files_and_open_folder(client, monkeypatch, tmp_path):
    spec = {"mode": "script", "entry": "a.py", "gpu": "T4"}
    run = client.post("/api/jobs", headers=AUTH, json=spec).json()
    state.update(run["id"], spec=spec)
    again = client.post(f"/api/runs/{run['id']}/repeat", headers=AUTH)
    assert again.status_code == 202 and again.json()["id"] != run["id"]
    legacy = state.add("x", [], "v", "T4", 1, state="done", job="old", mode="script", timeout=9)   # no spec stored
    r = client.post(f"/api/runs/{legacy['id']}/repeat", headers=AUTH)
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_spec"
    assert client.get(f"/api/runs/{run['id']}/files", headers=AUTH).json()["files"][0]["path"] == "out.txt"

    opened = []
    monkeypatch.setattr("gpuflare.api._open_folder", opened.append)
    assert client.post(f"/api/runs/{run['id']}/open-folder", headers=AUTH).status_code == 409      # nothing downloaded yet
    state.update(run["id"], pulled_to=str(tmp_path))
    assert client.post(f"/api/runs/{run['id']}/open-folder", headers=AUTH).json()["opened"] == str(tmp_path)
    assert opened == [str(tmp_path)]


def test_doctor_storage_and_account_endpoints(client, monkeypatch):
    from gpuflare import account, doctor, storage
    monkeypatch.setattr(doctor, "report", lambda out="": {"checks": [], "ok": 0, "warn": 0, "total": 0, "note": "n"})
    assert client.get("/api/doctor", headers=AUTH).json()["note"] == "n"
    monkeypatch.setattr(storage, "volume_report", lambda: {"volume": "v", "bytes": 5, "jobs": []})
    assert client.get("/api/storage", headers=AUTH).json()["volume"]["bytes"] == 5
    gone = []
    monkeypatch.setattr(storage, "delete_job", gone.append)
    assert client.delete("/api/storage/volume/hw16", headers=AUTH).json() == {"deleted": "hw16"} and gone == ["hw16"]
    monkeypatch.setattr(account, "info", lambda: {"signed_in": True, "workspace": "ws", "login_running": False})
    monkeypatch.setattr(account, "start_login", lambda: {"login_running": True})
    assert client.get("/api/account", headers=AUTH).json()["workspace"] == "ws"
    assert client.post("/api/account/login", headers=AUTH).json() == {"login_running": True}


def test_storage_refuses_unsafe_names_and_active_runs():
    from gpuflare import storage
    with pytest.raises(GpuflareError) as e:
        storage.delete_job("../etc")
    assert e.value.code == "invalid_job"
    state.add("a", ["c"], "v", "T4", 1, state="running", job="busy", mode="script", spec={}, timeout=9)
    with pytest.raises(GpuflareError) as e:
        storage.delete_job("busy")
    assert e.value.code == "run_active"


def test_fs_browse_lists_folders_first_and_filters(client, tmp_path):
    (tmp_path / "scenes").mkdir()
    for n in ["b.blend", "a.py", "notes.txt", ".hidden"]:
        (tmp_path / n).write_text("x")
    r = client.get("/api/fs", headers=AUTH, params={"path": str(tmp_path)}).json()
    assert r["entries"][0] == {"name": "scenes", "dir": True, "size": None}
    assert [e["name"] for e in r["entries"]] == ["scenes", "a.py", "b.blend", "notes.txt", ".hidden"]   # dotfiles last
    only = client.get("/api/fs", headers=AUTH, params={"path": str(tmp_path), "exts": ".blend"}).json()
    assert [e["name"] for e in only["entries"]] == ["scenes", "b.blend"]
    dirs = client.get("/api/fs", headers=AUTH, params={"path": str(tmp_path), "dirs_only": "true"}).json()
    assert [e["name"] for e in dirs["entries"]] == ["scenes"]
    # a file path shows its folder; the parent link lets the UI go up
    f = client.get("/api/fs", headers=AUTH, params={"path": str(tmp_path / "a.py")}).json()
    assert f["path"] == str(tmp_path.resolve()) and f["parent"]
    assert client.get("/api/fs", headers=AUTH).json()["path"]                                           # home by default
    assert client.get("/api/fs", headers=AUTH, params={"path": str(tmp_path / "nope" / "x")}).status_code in (200, 404)
