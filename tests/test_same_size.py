"""0.1.0 kept an old file whenever the new one had the same name and size, e.g. a retrained model.pt."""
import os
import threading
from pathlib import Path

from typer.testing import CliRunner

from gpuflare import cli, engine, state

from test_download import FakeVolume

RUN = {"mode": "script", "job": "unet", "volume": "v"}


def volume(monkeypatch, content: bytes, written: int) -> FakeVolume:
    vol = FakeVolume({"model.pt": content})
    vol.meet = threading.Barrier(1)
    vol.mtimes["model.pt"] = written
    monkeypatch.setattr(engine.modal.Volume, "from_name", lambda *a, **k: vol)
    return vol


def local_copy(folder: Path, content: bytes, stamped: int) -> Path:
    path = folder / "results" / "model.pt"
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    os.utime(path, (stamped, stamped))
    return path


def test_a_newer_file_of_the_same_size_is_downloaded(monkeypatch, tmp_path):
    volume(monkeypatch, b"NEW WEIGHTS", written=2_000_000)
    path = local_copy(tmp_path, b"OLD WEIGHTS", stamped=1_000_000)
    assert engine.run_files(RUN, tmp_path)["files"][0]["local"] is False
    engine.pull(RUN, tmp_path)
    assert path.read_bytes() == b"NEW WEIGHTS"
    assert int(path.stat().st_mtime) == 2_000_000       # stamped with the volume's time, whatever this PC's clock says
    assert engine.run_files(RUN, tmp_path)["files"][0]["local"] is True


def test_an_unchanged_file_is_not_downloaded_again(monkeypatch, tmp_path):
    vol = volume(monkeypatch, b"SAME WEIGHTS", written=1_000_000)
    engine.pull(RUN, tmp_path)
    engine.pull(RUN, tmp_path)
    assert vol.fetched == ["model.pt"]


def test_a_copy_downloaded_by_0_1_0_is_kept(monkeypatch, tmp_path):
    vol = volume(monkeypatch, b"SAME WEIGHTS", written=1_000_000)
    local_copy(tmp_path, b"SAME WEIGHTS", stamped=1_000_060)      # stamped when it was downloaded, a minute later
    engine.pull(RUN, tmp_path)
    assert vol.fetched == []


def test_a_drive_that_rounds_times_does_not_download_every_time(monkeypatch, tmp_path):
    vol = volume(monkeypatch, b"SAME WEIGHTS", written=1_000_001)
    local_copy(tmp_path, b"SAME WEIGHTS", stamped=1_000_000)      # FAT32 rounds an odd second down
    engine.pull(RUN, tmp_path)
    assert vol.fetched == []


def test_command_line_pull_gives_each_job_its_own_folder(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(cli, "_need_modal", lambda: None)
    monkeypatch.setattr(engine, "pull", lambda run, dest, progress=None: seen.append(Path(dest)) or
                        {"dest": str(Path(dest) / "results"), "files": 1, "bytes": 1})
    state.add("app", [], "vol", "T4", 1, job="unet", mode="script", state="done")
    assert CliRunner().invoke(cli.app, ["pull"]).exit_code == 0
    assert CliRunner().invoke(cli.app, ["pull", str(tmp_path / "mine")]).exit_code == 0
    monkeypatch.chdir(tmp_path)                                   # a relative folder means relative to where you are
    assert CliRunner().invoke(cli.app, ["pull", "out"]).exit_code == 0
    assert seen == [Path(state.under_home("gpuflare-out")).resolve() / "unet", (tmp_path / "mine").resolve() / "unet",
                    tmp_path.resolve() / "out" / "unet"]
