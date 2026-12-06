"""The sidecar contract, against a real `gpuflare serve` process (no Modal calls are made)."""
import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest

TOKEN = "s" * 32
CODE = "from gpuflare.cli import main; main()"


def _spawn(args, env_extra):
    env = {**os.environ, **env_extra}
    return subprocess.Popen([sys.executable, "-c", CODE, "serve", *args], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)


def _first_line(p, secs=40):
    box = []
    t = threading.Thread(target=lambda: box.append(p.stdout.readline()), daemon=True)
    t.start()
    t.join(secs)
    assert box, "no ready line within timeout"
    return box[0]


def _req(port, path, token=None, method="GET", headers=None):
    h = dict(headers or {})
    if token:
        h["Authorization"] = f"Bearer {token}"
    try:
        r = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, headers=h), timeout=10)
        return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def test_refuses_to_start_without_token():
    env = {k: v for k, v in os.environ.items() if k != "GPUFLARE_TOKEN"}
    r = subprocess.run([sys.executable, "-c", CODE, "serve"], capture_output=True, text=True, env=env, timeout=60,
                       stdin=subprocess.DEVNULL)
    assert r.returncode != 0 and "GPUFLARE_TOKEN" in r.stderr and r.stdout == ""


def test_sidecar_contract():
    p = _spawn(["--allow-origin", "http://tauri.localhost"], {"GPUFLARE_TOKEN": TOKEN})
    try:
        line = _first_line(p)
        ready = json.loads(line)                                   # exactly one JSON line, flushed
        assert ready["event"] == "ready" and ready["port"] > 0 and ready["version"]
        port = ready["port"]

        assert _req(port, "/api/gpus")[0] == 401
        status, _, body = _req(port, "/api/gpus", TOKEN)
        assert status == 200 and json.loads(body)["cost_includes"] == ["gpu"]
        # token is never echoed anywhere in the response
        assert TOKEN.encode() not in body
        # the allowed Tauri origin passes preflight without a token; a stranger does not
        s, h, _ = _req(port, "/api/jobs", method="OPTIONS", headers={
            "Origin": "http://tauri.localhost", "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type"})
        assert s == 200 and h["access-control-allow-origin"] == "http://tauri.localhost"
        s, _, _ = _req(port, "/api/jobs", method="OPTIONS", headers={
            "Origin": "http://evil.example", "Access-Control-Request-Method": "POST"})
        assert s == 400

        p.stdin.close()                                            # parent "dies": the sidecar must exit
        assert p.wait(timeout=20) == 0
        rest = p.stdout.read()
        assert rest == "", f"stdout carried more than the ready line: {rest!r}"
    finally:
        if p.poll() is None:
            p.kill()


def test_ui_command_serves_page_and_token_from_url_works():
    import re
    env = {**os.environ}
    env.pop("GPUFLARE_TOKEN", None)
    p = subprocess.Popen([sys.executable, "-c", CODE, "ui", "--no-browser"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True, env=env)
    try:
        port = json.loads(_first_line(p))["port"]
        err = []
        t = threading.Thread(target=lambda: err.extend([p.stderr.readline(), p.stderr.readline()]), daemon=True)
        t.start()
        t.join(20)
        m = re.search(r"#token=(\S+)", "".join(err))
        assert m, f"no dashboard URL on stderr: {err!r}"
        token = m.group(1)
        s, h, body = _req(port, "/")
        assert s == 200 and b"gpuflare" in body and token.encode() not in body
        assert "content-security-policy" in {k.lower() for k in h}
        assert _req(port, "/api/gpus")[0] == 401
        assert _req(port, "/api/gpus", token)[0] == 200
        # same-origin browser calls carry an Origin header: the page's own origin must be accepted
        assert _req(port, "/api/gpus", token, headers={"Origin": f"http://127.0.0.1:{port}"})[0] == 200
    finally:
        p.kill()
