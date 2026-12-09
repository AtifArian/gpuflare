"""No test may ever touch the real .gpuflare folder (run history and settings)."""
import pytest


@pytest.fixture(autouse=True)
def _own_data_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("GPUFLARE_HOME", str(tmp_path / "gf"))
