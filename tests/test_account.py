"""Sign-in changes made by another process must be picked up without restarting. No Modal calls."""
import os

import pytest
from modal import config as mc
from modal.client import _Client

from gpuflare import account, doctor, state
from gpuflare.errors import GpuflareError


@pytest.fixture
def modal_file(tmp_path, monkeypatch):
    path = tmp_path / "modal.toml"
    for var in ("MODAL_TOKEN_ID", "MODAL_TOKEN_SECRET", "MODAL_PROFILE"):
        monkeypatch.delenv(var, raising=False)
    for name in ("user_config_path", "_user_config", "_profile"):
        monkeypatch.setattr(mc, name, getattr(mc, name))     # restored afterwards
    mc.user_config_path = str(path)
    mc._user_config = {}
    monkeypatch.setattr(doctor, "_stamp", None)

    def write(text: str, tick: int):
        path.write_text(text)
        os.utime(path, ns=(tick, tick))                      # coarse file clocks would hide a quick rewrite

    return write


def test_sign_in_and_account_switch_are_seen(modal_file, monkeypatch):
    assert hasattr(_Client, "_client_from_env")          # if Modal renames it, resetting it would silently do nothing
    monkeypatch.setattr(_Client, "_client_from_env", None)
    assert not doctor.has_token()
    modal_file('[one]\ntoken_id = "a"\ntoken_secret = "b"\nactive = true\n', 1_000_000_000)
    assert doctor.has_token()
    _Client._client_from_env = object()                  # a connection made with the old account
    modal_file('[one]\ntoken_id = "a"\ntoken_secret = "b"\n[two]\ntoken_id = "c"\ntoken_secret = "d"\nactive = true\n',
               2_000_000_000)
    assert doctor.has_token() and mc._profile == "two" and _Client._client_from_env is None


def test_switch_refused_while_a_job_runs(monkeypatch):
    monkeypatch.setattr(state, "list_runs", lambda: [{"state": "running"}])
    monkeypatch.setattr(account, "_cli", lambda *a: pytest.fail("must not touch Modal"))
    with pytest.raises(GpuflareError, match="stop it"):
        account.switch("two")


def test_switch_only_to_a_known_profile(monkeypatch):
    monkeypatch.setattr(state, "list_runs", lambda: [])
    monkeypatch.setattr(account, "profiles", lambda: [{"name": "one", "active": True}])
    with pytest.raises(GpuflareError):
        account.switch("--help")


def test_dashboard_opens_when_signed_out(monkeypatch):
    from typer.testing import CliRunner

    from gpuflare import cli, server
    opened = []
    monkeypatch.setattr(doctor, "has_token", lambda: False)
    monkeypatch.setattr(server, "serve", lambda **kw: opened.append(kw))
    assert CliRunner().invoke(cli.app, ["ui", "--no-browser"]).exit_code == 0 and opened


def test_rejected_token_counts_as_signed_out(monkeypatch):
    monkeypatch.delenv("MODAL_TOKEN_ID", raising=False)
    monkeypatch.setattr(doctor, "has_token", lambda: True)
    monkeypatch.setattr(account, "profiles",
                        lambda: [{"name": "one", "workspace": "Unknown (authentication failure)", "active": True}])
    assert account.info()["signed_in"] is False and account.info()["expired"] is True
    monkeypatch.setattr(account, "profiles", lambda: [{"name": "one", "workspace": "Unknown (timed out)", "active": True}])
    assert account.info()["signed_in"] is True and account.info()["workspace"] == "one"


@pytest.mark.parametrize("signed_in", [True, False])
def test_adding_an_account_does_not_switch_to_it(monkeypatch, signed_in):
    started = []
    monkeypatch.setattr(account, "_login", None)
    monkeypatch.setattr(account, "info", lambda: {"signed_in": signed_in})
    monkeypatch.setattr(account.subprocess, "Popen", lambda args, **kw: started.append(args) or FakeLogin())
    account.start_login()
    assert ("--no-activate" in started[0]) is signed_in


class FakeLogin:
    stdout: list = []
    code = None

    def poll(self):
        return self.code

    def terminate(self):
        self.code = 1


def test_sign_in_link_and_code_reach_the_dashboard_and_cancel_clears_them(monkeypatch):
    monkeypatch.setattr(account, "profiles", lambda: [])
    monkeypatch.setattr(account, "_prompt", {})
    monkeypatch.setattr(account, "_login", FakeLogin())
    account._watch(["Was not able to launch web browser\n", "https://modal.com/token-flow/tf-abc\n", "\n",
                    "Enter this code: WXYZ-1234\n", "Verifying token against https://api.modal.com\n"])
    shown = account.info()
    assert (shown["login_url"], shown["login_code"]) == ("https://modal.com/token-flow/tf-abc", "WXYZ-1234")
    after = account.cancel_login()
    assert not after["login_running"] and not after["login_failed"] and after["login_url"] is None
