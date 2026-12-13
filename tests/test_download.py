"""Downloading and joining results, against a fake volume and a fake engine: no Modal, no cost."""
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from gpuflare import engine, join, settings, state
from gpuflare.api import create_app
from gpuflare.errors import GpuflareError

from test_api import AUTH, ORIGIN, TOKEN, FakeEngine

RUN = {"mode": "blender", "job": "hw", "volume": "v"}


class FakeVolume:
    def __init__(self, files, together=1):
        self.files, self.fetched, self.fail = files, [], None
        self.mtimes = {}                                         # when each file was written to the volume
        self.meet = threading.Barrier(together, timeout=5)       # only passes if `together` downloads overlap

    def listdir(self, sub, recursive=False):
        return [SimpleNamespace(path=f"{sub}/{n}", size=len(b), type=1, mtime=self.mtimes.get(n, 1_000_000))
                for n, b in self.files.items()]

    def read_file_into_fileobj(self, path, f):
        name = path.rsplit("/", 1)[1]
        self.meet.wait()
        if name == self.fail:
            f.write(b"half")
            raise OSError("boom")
        f.write(self.files[name])
        self.fetched.append(name)


def frames(n):
    return {f"frame_{i:04d}.png": b"x" * i for i in range(1, n + 1)}


@pytest.fixture
def vol(monkeypatch):
    v = FakeVolume(frames(8), together=4)
    monkeypatch.setattr(engine.modal.Volume, "from_name", lambda *a, **k: v)
    return v


def test_pull_fetches_several_files_at_once_and_skips_what_is_there(vol, tmp_path):
    (tmp_path / "frames").mkdir()
    for i in (1, 2):
        (tmp_path / "frames" / f"frame_{i:04d}.png").write_bytes(b"x" * i)
    (tmp_path / "frames" / "frame_0003.png").write_bytes(b"x")          # wrong size: fetched again
    vol.meet = threading.Barrier(3, timeout=5)                           # 6 to fetch
    seen, landed = [], []
    res = engine.pull(RUN, tmp_path, lambda *p: seen.append(p), on_file=landed.append)
    assert sorted(vol.fetched) == [f"frame_{i:04d}.png" for i in range(3, 9)]
    assert res["files"] == 8 and res["bytes"] == 36 and seen[-1] == (8, 8, 36, 36) and len(landed) == 8
    assert landed[:2] == ["frame_0001.png", "frame_0002.png"]            # what is already here is counted first
    assert not list(tmp_path.rglob("*.part"))


def test_pull_only_the_chosen_files_and_list_says_which_are_here(vol, tmp_path):
    vol.meet = threading.Barrier(2, timeout=5)
    engine.pull(RUN, tmp_path, only=["frame_0002.png", "frame_0005.png"])
    assert sorted(vol.fetched) == ["frame_0002.png", "frame_0005.png"]
    listed = engine.run_files(RUN, tmp_path)
    assert listed["count"] == 8 and listed["folder"] == str((tmp_path / "frames").resolve())
    assert [f["path"] for f in listed["files"] if f["local"]] == ["frame_0002.png", "frame_0005.png"]
    assert not any(f["local"] for f in engine.run_files(RUN)["files"])   # no folder: nothing counts as downloaded
    with pytest.raises(GpuflareError):
        engine.pull(RUN, tmp_path, only=["../../secret"])


def test_a_failed_download_leaves_no_half_file(vol, tmp_path):
    vol.meet = threading.Barrier(1)
    vol.fail = "frame_0004.png"
    with pytest.raises(GpuflareError) as e:
        engine.pull(RUN, tmp_path)
    assert e.value.code == "pull_failed" and "frame_0004.png" in e.value.message
    assert not (tmp_path / "frames" / "frame_0004.png").exists() and not list(tmp_path.rglob("*.part"))


def test_join_refuses_gaps_instead_of_making_a_short_video(tmp_path):
    for i in (1, 2, 3, 5):
        (tmp_path / f"frame_{i:04d}.png").write_bytes(b"x")
    with pytest.raises(RuntimeError, match="starting at frame 4"):
        join.count_frames(tmp_path, 1, 6)
    (tmp_path / "frame_0004.png").write_bytes(b"x")
    assert join.count_frames(tmp_path, 1, 6) == 5                        # stopped run: join what was rendered
    with pytest.raises(RuntimeError, match="1 frame"):
        join.count_frames(tmp_path, 1, 6, complete=True)                 # finished run: frame 6 must be here
    assert join.count_frames(tmp_path, 1, 3) == 3                        # frames of an older, longer run are ignored
    with pytest.raises(RuntimeError, match="No frames"):
        join.count_frames(tmp_path, 100, 200)


class JoinEngine(FakeEngine):
    def __init__(self):
        super().__init__()
        self.started, self.waited = [], []

    def start_cloud_join(self, run, fps):
        self.started.append(fps)
        return "fc-join"

    def finish_cloud_join(self, run, call, dest):
        self.waited.append(call)
        return f"{dest}/hw.mp4"


def finished_render():
    return state.add("a", ["c"], "v", "L4", 1, state="done", job="hw", mode="blender", kind="run", spec={},
                     timeout=9, start=1, end=3, fps=30)


def wait_join(c, run_id, want):
    end = time.time() + 5
    while time.time() < end:
        j = next(r for r in c.get("/api/runs", headers=AUTH).json() if r["id"] == run_id)["join"]
        if j["state"] == want:
            return j
        time.sleep(0.02)
    raise AssertionError(j)


def test_cloud_join_needs_no_download_and_survives_a_restart(tmp_path):
    fake = JoinEngine()
    with TestClient(create_app(TOKEN, [ORIGIN], engine=fake)) as c:
        run = finished_render()
        url = f"/api/runs/{run['id']}/join"
        assert c.post(url, headers=AUTH, json={"where": "cloud", "dest": str(tmp_path)}).status_code == 202
        j = wait_join(c, run["id"], "done")
        assert j["where"] == "cloud" and j["output"].endswith("hw.mp4") and fake.started == [30]

        # gpuflare was closed while Modal was still joining: the next list picks the call up again
        state.update(run["id"], join={"state": "running", "where": "cloud", "dest": str(tmp_path), "call": "fc-old"})
        assert wait_join(c, run["id"], "done")["output"].endswith("hw.mp4")
        assert fake.waited[-1] == "fc-old" and fake.started == [30]       # not started a second time

        # a join on this computer cannot be picked up again
        state.update(run["id"], join={"state": "running", "where": "pc", "call": None})
        assert "closed during the join" in wait_join(c, run["id"], "error")["error"]


def test_join_on_this_pc_reports_missing_frames(tmp_path, monkeypatch):
    monkeypatch.setattr(join.shutil, "which", lambda _: "ffmpeg")
    (tmp_path / "frames").mkdir()
    (tmp_path / "frames" / "frame_0001.png").write_bytes(b"x")
    with TestClient(create_app(TOKEN, [ORIGIN], engine=JoinEngine())) as c:
        run = finished_render()
        assert c.post(f"/api/runs/{run['id']}/join", headers=AUTH, json={"dest": str(tmp_path)}).status_code == 202
        assert "starting at frame 2" in wait_join(c, run["id"], "error")["error"]


def test_new_settings_are_remembered():
    assert settings.load()["warn_cloud_join"] is True
    saved = settings.update({"warn_cloud_join": False, "nav_collapsed": True, "runs_list_hidden": True})
    assert (saved["warn_cloud_join"], saved["nav_collapsed"], saved["runs_list_hidden"]) == (False, True, True)
    assert settings.reset()["warn_cloud_join"] is True
