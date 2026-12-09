"""An edited scene must render fresh; an unchanged one resumes; nothing rendered is deleted. No Modal."""
import os
import time

import pytest

from gpuflare import engine, state
from gpuflare.job import Job


@pytest.fixture
def scene(tmp_path):
    f = tmp_path / "hw.blend"
    f.write_bytes(b"BLENDER17-01v0502")
    os.utime(f, (time.time() - 100, time.time() - 100))
    return f


def render(scene, **kw):
    return engine.begin(Job(mode="blender", entry=str(scene), frame_start=1, frame_end=40, **kw))


def test_same_scene_resumes_and_an_edited_one_gets_its_own_folder(scene):
    first = render(scene)
    assert first["frames_dir"].startswith("frames-")
    assert render(scene)["frames_dir"] == first["frames_dir"]                 # retry or repeat: resume
    time.sleep(1.1)
    scene.write_bytes(b"BLENDER17-01v0502 edited")
    edited = render(scene)
    assert edited["frames_dir"] != first["frames_dir"]
    assert state.get(first["id"])["frames_dir"] == first["frames_dir"]        # the old run still finds its frames
    time.sleep(1.1)
    assert render(scene, blender_build="5.2.1")["frames_dir"] != edited["frames_dir"]


def test_same_name_from_another_folder_does_not_share_frames(scene, tmp_path):
    first = render(scene)
    other = tmp_path / "other" / "hw.blend"
    other.parent.mkdir()
    other.write_bytes(b"BLENDER17-01v0502 a different scene")
    time.sleep(1.1)
    assert render(other)["frames_dir"] != first["frames_dir"]


def test_a_render_from_before_versions_is_reused_only_if_the_file_is_unchanged(scene):
    state.add("a", ["c"], "v", "L4", 1, state="done", kind="run", job="hw", mode="blender",
              spec={"entry": str(scene)}, timeout=9)
    again = render(scene)
    assert again["frames_dir"] == "frames"                                    # no needless re-render
    assert render(scene)["frames_dir"] == "frames"                            # and it stays that way
    scene.write_bytes(b"BLENDER17-01v0502 edited")
    assert render(scene)["frames_dir"] != "frames"


def test_every_reader_uses_the_runs_own_folder(scene):
    run = render(scene)
    assert engine._pull_sub(run) == f"hw/{run['frames_dir']}"
    assert engine._pull_sub({"job": "old", "mode": "blender"}) == "old/frames"


def test_the_run_list_is_never_read_half_written():
    import threading
    for i in range(30):
        state.add("a", [], "v", "L4", 1, job=f"j{i}", note="x" * 2000)
    ids = [r["id"] for r in state.list_runs()]
    errors, stop = [], threading.Event()

    def read():
        while not stop.is_set():
            try:
                assert len(state.list_runs()) == 30
            except Exception as e:
                errors.append(e)

    readers = [threading.Thread(target=read) for _ in range(4)]
    for t in readers:
        t.start()
    for i in range(60):
        state.update(ids[i % 30], note="y" * (2000 + i))
    stop.set()
    for t in readers:
        t.join()
    assert not errors, errors[:2]
