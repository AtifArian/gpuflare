import gzip, json
import pytest
from gpuflare import blend, chunks, job, notebook


def test_chunks_cover_range_exactly():
    r = chunks.split_frames(1, 1392, 10)
    assert len(r) == 10 and r[0][0] == 1 and r[-1][1] == 1392
    assert all(a[1] + 1 == b[0] for a, b in zip(r, r[1:]))


def test_chunks_respect_min_size():
    assert chunks.split_frames(1, 30, 10, min_chunk=20) == [(1, 30)]
    assert len(chunks.split_frames(5, 5, 4)) == 1


def test_blend_versions(tmp_path):
    p = tmp_path / "a.blend"
    p.write_bytes(b"BLENDER-v405" + b"\0" * 60)
    assert blend.blend_version(p) == "4.5"
    p.write_bytes(b"BLENDER17-01v0500" + b"\0" * 60)
    assert blend.blend_version(p) == "5.0"
    p.write_bytes(gzip.compress(b"BLENDER_v293" + b"\0" * 60))
    assert blend.blend_version(p) == "2.93"
    p.write_bytes(b"nope")
    with pytest.raises(ValueError):
        blend.blend_version(p)


def test_blend_zstd(tmp_path):
    zstandard = pytest.importorskip("zstandard")
    p = tmp_path / "z.blend"
    p.write_bytes(zstandard.ZstdCompressor().compress(b"BLENDER-v403" + b"\0" * 60))
    assert blend.blend_version(p) == "4.3"


def test_job_roundtrip(tmp_path):
    j = job.Job(mode="blender", entry=r"C:\x\scene.blend", frame_end=100, count=4)
    job.dump(j, tmp_path / "job.toml")
    j2 = job.load(tmp_path / "job.toml")
    assert j2.entry == "C:/x/scene.blend" and j2.count == 4


def test_job_rejects_unknown_key(tmp_path):
    (tmp_path / "j.toml").write_text('entry = "a.py"\nbogus = 1\n')
    with pytest.raises(ValueError):
        job.load(tmp_path / "j.toml")


def test_notebook_magics(tmp_path):
    nb = {"cells": [{"cell_type": "code", "source": ["%matplotlib inline\n", "!pip install x\n", "print(1)"]},
                    {"cell_type": "code", "source": "%%time\nprint(2)"}]}
    p = tmp_path / "n.ipynb"
    p.write_text(json.dumps(nb))
    code, skipped = notebook.ipynb_to_py(p)
    compile(code, "n.py", "exec")
    assert "print(1)" in code and skipped == 3 and "print(2)" in code  # %%time keeps its body
    nb["cells"].append({"cell_type": "code", "source": "%%bash\nls -la"})
    p.write_text(json.dumps(nb))
    code, _ = notebook.ipynb_to_py(p)
    compile(code, "n.py", "exec")
    assert "ls -la" not in code


def test_no_cloud_join():
    from gpuflare import remote
    assert not hasattr(remote, "join")


def test_missing_runs_skips_done_frames(tmp_path):
    from gpuflare import remote
    for n in (3, 4, 7):
        (tmp_path / f"frame_{n:04d}.png").write_bytes(b"x")
    assert remote._missing_runs(tmp_path, 1, 8) == [[1, 2], [5, 6], [8, 8]]
