"""Running a student's notebook without asking them anything: what is sent, installed and downloaded. No Modal."""
import json
from contextlib import contextmanager

import pytest

from gpuflare import datasets, engine, preflight, projects, remote
from gpuflare.job import Job


def notebook_file(path, *cells):
    cells = [{"cell_type": "code", "source": c, "outputs": [{"text": "x" * 5000}]} for c in cells]
    path.write_text(json.dumps({"cells": cells}), encoding="utf-8")
    return path


@pytest.fixture
def project(tmp_path):
    (tmp_path / "helpers.py").write_text("import yaml\nfrom models.net import Net\n")
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / "net.py").write_text("import torch\n")
    (tmp_path / "train.csv").write_text("a\n1\n")
    (tmp_path / "huge_unused.bin").write_bytes(b"0" * 100)
    (tmp_path / ".env").write_text("SECRET=1\n")
    return notebook_file(tmp_path / "nb.ipynb",
                         "!pip install -q timm==1.0.0\nimport os, helpers, timm\nimport mystery_lib",
                         "import pandas as pd\nfrom sklearn import svm\ndf = pd.read_csv('train.csv')\nopen('.env')\ndisplay(df)")


def test_only_what_the_code_uses_is_sent(project):
    found = projects.analyze(project)
    assert [f.as_posix() for f in found["files"]] == ["helpers.py", "models/net.py", "train.csv"]


def test_packages_come_from_imports_and_pip_lines(project):
    wanted, unknown = projects.packages(project)
    assert wanted == ["pandas", "pyyaml", "scikit-learn", "timm==1.0.0", "torch"]
    assert unknown == ["mystery_lib"]                       # never installed by guessing a name


def test_inspect_reads_the_file_as_it_is_now(project):
    before = preflight.inspect("script", str(project))
    assert before["ok"] and before["sends"] == ["helpers.py", "models/net.py", "train.csv"]
    notebook_file(project, "print(1)")                      # the student edits it and picks it again
    after = preflight.inspect("script", str(project))
    assert after["size_bytes"] < before["size_bytes"] and after["sends"] == [] and after["packages"] == []


def test_kaggle_links():
    for link in ("https://www.kaggle.com/datasets/uciml/iris", "kaggle.com/datasets/uciml/iris?select=Iris.csv",
                 "kaggle:uciml/iris", 'path = kagglehub.dataset_download("uciml/iris")'):
        assert datasets.kaggle_handle(link) == "uciml/iris" and datasets.kaggle_problem(link) is None
    assert datasets.kaggle_handle("data/raw") is None and datasets.kaggle_problem("C:/data") is None
    assert "sign-in" in datasets.kaggle_problem("https://www.kaggle.com/competitions/titanic")
    assert datasets.kaggle_problem("https://www.kaggle.com/code/a/b")


def test_preflight_accepts_a_dataset_link_and_refuses_a_competition(project):
    ok = preflight.preflight(Job(mode="script", entry=str(project), data="https://www.kaggle.com/datasets/uciml/iris"))
    assert ok["ok"] and any("mystery_lib" in w for w in ok["warnings"])
    bad = preflight.preflight(Job(mode="script", entry=str(project), data="https://www.kaggle.com/c/titanic"))
    assert not bad["ok"] and "sign-in" in bad["errors"][0]


def test_upload_sends_the_script_and_its_files_not_the_folder_or_kaggle_data(project, monkeypatch):
    sent = []

    class Volume:
        def read_file(self, path):
            raise FileNotFoundError

        @contextmanager
        def batch_upload(self, force=False):
            class B:
                put_file = staticmethod(lambda local, remote: sent.append(remote))
                put_directory = staticmethod(lambda local, remote: sent.append(remote + "/"))
            yield B()

    monkeypatch.setattr(engine.modal.Volume, "from_name", lambda *a, **k: Volume())
    engine.upload(Job(mode="script", entry=str(project), data="kaggle:uciml/iris"))
    assert sorted(sent) == ["nb/in/helpers.py", "nb/in/models/net.py", "nb/in/nb.py", "nb/in/train.csv"]


def test_files_the_script_saves_are_collected_as_results(tmp_path, monkeypatch):
    work = tmp_path / "job" / "in"
    work.mkdir(parents=True)
    (work / "main.py").write_text("open('submission.csv', 'w').write('ok')\n")
    links = []
    monkeypatch.setattr(remote, "ROOT", str(tmp_path))
    monkeypatch.setattr(remote, "_reload", lambda: None)
    monkeypatch.setattr(remote, "_commit", lambda: None)
    monkeypatch.setattr(remote, "_link", lambda target, name: links.append(name))    # container paths
    monkeypatch.setattr(remote.subprocess, "run", lambda cmd, check, cwd: (cwd / "submission.csv").write_text("ok"))
    remote.run_script("job", "main.py", "", "iris")
    assert (tmp_path / "job" / "results" / "submission.csv").read_text() == "ok"
    assert (work / "main.py").exists() and not (work / "submission.csv").exists()
    assert {"/data", "/results", "/kaggle/working", "/kaggle/input/iris"} <= set(links)


def test_an_unchanged_scene_is_opened_in_blender_once(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(preflight, "_run_blender", lambda f: opened.append(f) or {"engine": "CYCLES"})
    scene = tmp_path / "s.blend"
    scene.write_bytes(b"one")
    assert preflight.blend_info(scene) == preflight.blend_info(scene) and len(opened) == 1
    scene.write_bytes(b"edited")
    preflight.blend_info(scene)
    assert len(opened) == 2


def test_old_relative_kaggle_paths_still_work(tmp_path):
    nb = notebook_file(tmp_path / "a.ipynb", "open('../input/iris/Iris.csv')")
    from gpuflare import notebook
    assert "'/kaggle/input/iris/Iris.csv'" in notebook.ipynb_to_py(nb)[0]
