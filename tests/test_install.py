"""What an installed copy needs: one data folder per user, and jobs that don't share files by accident."""
from pathlib import Path

from gpuflare import plan, state
from gpuflare.job import Job


def test_data_folder_is_per_user_unless_one_sits_here(monkeypatch, tmp_path):
    monkeypatch.delenv("GPUFLARE_HOME")
    monkeypatch.chdir(tmp_path)
    assert state.home() == Path.home() / ".gpuflare"
    assert Path(state.under_home("gpuflare-out")) == Path.home() / "gpuflare-out"
    (tmp_path / ".gpuflare").mkdir()                      # an early build's folder keeps working
    assert state.home() == Path(".gpuflare")
    assert state.under_home("gpuflare-out") == "gpuflare-out"


def test_same_file_name_in_another_project_gets_its_own_job(tmp_path):
    def job(folder):
        return Job(mode="script", entry=str(tmp_path / folder / "train.ipynb"))
    first, second = job("a"), job("b")
    assert plan.job_name(first) == "train"
    state.add("app", [], "vol", "T4", 1, job="train", spec={"entry": first.entry})
    assert plan.job_name(first) == "train"                # running it again finds its checkpoints
    other = plan.job_name(second)
    assert other.startswith("train-") and other == plan.job_name(second)
    state.add("app", [], "vol", "T4", 1, job=other, spec={"entry": second.entry})
    assert plan.job_name(second) == other and plan.job_name(first) == "train"
