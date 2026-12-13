"""Two bugs found on a real run: a stopped run showed $0.00, and the log view crashed on Windows."""
import time

from gpuflare import engine, state


def test_stopped_run_keeps_its_cost(monkeypatch):
    run = state.add("app", ["fc-1"], "vol", "T4", 1, state="running", job="j", mode="script", timeout=3600)
    state.update(run["id"], spawned=time.time() - 200)
    monkeypatch.setattr(engine, "status", lambda r: {"state": "running"})

    class Call:
        def cancel(self):
            pass
    monkeypatch.setattr(engine.modal.FunctionCall, "from_id", lambda cid: Call())
    assert engine.cancel(state.get(run["id"])) == "cancelled"
    assert abs(state.get(run["id"])["cost"] - 200 * engine.rate("T4")) < 0.001


def test_log_reader_asks_modal_for_utf8_and_follows_a_live_run(monkeypatch):
    seen = []
    monkeypatch.setattr(engine.subprocess, "Popen", lambda cmd, **kw: seen.append((cmd, kw)))
    engine.LogStream({"app_id": "ap-1", "state": "running"})
    engine.LogStream({"app_id": "ap-1", "state": "done"})
    assert seen[0][1]["env"]["PYTHONIOENCODING"] == "utf-8"
    assert seen[0][1]["env"]["PYTHONUNBUFFERED"] == "1"
    assert "--follow" in seen[0][0] and "--follow" not in seen[1][0]
