"""Estimates learn from finished renders. No Modal."""
import threading
import time

import pytest

from gpuflare import engine, estimate, history, plan, state


def frames(spawned, n, per=1.0, startup=30.0):
    return {f"frame_{i:04d}.png": spawned + startup + i * per for i in range(1, n + 1)}


def test_measure_runs_the_estimate_formula_backwards():
    assert plan.measure_render(frames(1000, 100, per=1.5), 1, 100, 1, 1000, 30) == pytest.approx(1.5)
    assert plan.measure_render(frames(1000, 100, per=1.5), 1, 100, 2, 1000, 30) == pytest.approx(3.0)   # two GPUs
    some = frames(1000, 100)
    some["frame_0001.png"] = 500.0                                       # left over from an earlier run: not learned
    assert plan.measure_render(some, 1, 100, 1, 1000, 30) is None
    del some["frame_0001.png"]
    assert plan.measure_render(some, 1, 100, 1, 1000, 30) is None
    assert plan.measure_render({"frame_0001.png": 0}, 1, 1, 1, 1000, 30) is None      # no timestamp


@pytest.fixture
def scene(tmp_path):
    f = tmp_path / "s.blend"
    f.write_bytes(b"BLENDER17-01v0502")
    return f


def finished_run(scene, **kw):
    run = state.add("a", ["c"], "v", "L4", 1, state="done", kind="run", job="s", mode="blender", timeout=9999,
                    spec={"entry": str(scene)}, start=1, end=100, **kw)
    state.update(run["id"], spawned=run["started"])
    return state.get(run["id"])


def test_a_render_is_learned_once_with_the_key_it_was_launched_with(scene):
    key = history.scene_key(scene)
    history.record(key, "frame", "L4", s_per_frame=1.0, startup_s=30.0)          # the test render
    run = finished_run(scene, scene_key=key)
    scene.write_bytes(b"BLENDER17-01v0502 edited")                                # saved again meanwhile
    made = frames(run["spawned"], 100, per=1.5)
    racing = [threading.Thread(target=engine._learn, args=(run, made)) for _ in range(4)]
    for t in racing:
        t.start()
    for t in racing:
        t.join()
    renders = [r for r in history._all() if r.get("source") == "render"]
    assert len(renders) == 1 and renders[0]["key"] == key
    assert renders[0]["s_per_frame"] == pytest.approx(1.5) and renders[0]["ratio"] == pytest.approx(1.5)


def test_an_old_run_of_a_since_edited_file_is_not_learned(scene):
    run = finished_run(scene)                                                     # no stored key
    time.sleep(0.01)
    scene.write_bytes(b"BLENDER17-01v0502 edited")
    state.update(run["id"], started=time.time() - 100, spawned=time.time() - 100)
    engine._learn(state.get(run["id"]), frames(time.time() - 100, 100, per=0.5))
    assert not history._all()


def test_a_render_beats_a_test_and_corrects_other_scenes(scene, tmp_path):
    key = history.scene_key(scene)
    history.record(key, "frame", "L4", s_per_frame=1.0, startup_s=30.0)
    history.record_render(key, "L4", 1.5, 30.0)
    history.record(key, "frame", "L4", s_per_frame=1.0, startup_s=30.0)           # tested again afterwards
    t = estimate.blender_table(str(scene), 100, 1)
    row = {r["name"]: r for r in t["rows"]}["L4"]
    assert row["s_per_frame"] == pytest.approx(1.5) and row["basis"] == "your finished render"
    assert t["baseline"]["source"] == "render" and t["adjusted"] is None

    other = tmp_path / "next.blend"
    other.write_bytes(b"BLENDER17-01v0502 other")
    history.record(history.scene_key(other), "frame", "L4", s_per_frame=2.0, startup_s=30.0)
    t = estimate.blender_table(str(other), 100, 1)
    row = {r["name"]: r for r in t["rows"]}["L4"]
    assert row["s_per_frame"] == pytest.approx(3.0) and t["adjusted"] == pytest.approx(1.5)
    assert row["basis"] == "a test, adjusted ×1.5"


def test_the_correction_is_clamped(scene):
    key = history.scene_key(scene)
    history.record(key, "frame", "L4", s_per_frame=0.1, startup_s=30.0)
    history.record_render(key, "L4", 5.0, 30.0)
    assert history.correction() == (3.0, 1)


def test_a_tested_render_is_still_learned_after_the_file_was_saved_again(scene):
    old_key = history.scene_key(scene)
    history.record(old_key, "frame", "L4", s_per_frame=1.0, startup_s=30.0)       # tested, then rendered
    run = finished_run(scene)                                                     # an old record with no stored key
    state.update(run["id"], started=time.time(), spawned=run["spawned"])
    time.sleep(0.05)
    scene.write_bytes(b"BLENDER17-01v0502 saved again later")                     # after the render started
    assert engine._launch_key(state.get(run["id"])) == old_key
    engine._learn(state.get(run["id"]), frames(run["spawned"], 100, per=1.5))
    assert history.correction()[0] == pytest.approx(1.5, abs=0.01)
