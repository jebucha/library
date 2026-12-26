"""Builds and starts the compose service with a sample database."""

import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

pytestmark = pytest.mark.container

ROOT = Path(__file__).parent.parent
TOKEN = "y" * 40
PROJECT = "library-test"


def http(url, body=None, token=None):
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body else None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=10) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, ""
    except OSError:
        return 0, ""


def test_compose_service(source, converter, run_ingest, db):
    converter.add_pdf(source / "Birds.pdf", ["The heron stands alone."])
    run_ingest()
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    # podman-compose works without Podman's API socket, which is often off.
    command = ["podman-compose"] if shutil.which("podman-compose") else ["docker", "compose"]
    env = os.environ | {
        "LIBRARY_MCP_TOKEN": TOKEN,
        "LIBRARY_ALLOWED_HOSTS": "",
        "LIBRARY_BIND": "127.0.0.1",
        "LIBRARY_PORT": str(port),
        "LIBRARY_DATA": str(db.parent),
    }

    def compose(*args, check=True):
        return subprocess.run([*command, "-p", PROJECT, *args], cwd=ROOT, env=env, check=check, capture_output=True, text=True)

    def inside(code):
        return compose("exec", "-T", "library", "/app/.venv/bin/python", "-c", code, check=False)

    url = f"http://127.0.0.1:{port}"
    try:
        started = compose("up", "-d", "--build", check=False)
        assert started.returncode == 0, (started.stdout + started.stderr)[-3000:]
        deadline = time.monotonic() + 40
        while (health := http(f"{url}/health"))[0] != 200 and time.monotonic() < deadline:
            time.sleep(0.5)
        assert health == (200, "ok"), compose("logs", check=False).stdout[-2000:]

        search = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "search_library", "arguments": {"query": "heron"}}}
        assert http(f"{url}/mcp", search)[0] == 401
        status, body = http(f"{url}/mcp", search, TOKEN)
        assert status == 200 and "Birds" in body

        user = inside("import os; print(os.getuid())")
        assert user.returncode == 0 and user.stdout.strip() == "10001"
        for path in ("/data/new", "/data/library.db", "/app/new"):
            failed = inside(f"open({path!r}, 'ab')")
            assert failed.returncode != 0
            assert "Read-only file system" in failed.stderr or "Permission denied" in failed.stderr
        mounts = [line.split() for line in inside("print(open('/proc/mounts').read())").stdout.splitlines() if line]
        for target in ("/", "/data"):
            assert "ro" in [m[3] for m in mounts if m[1] == target][-1].split(",")
        for package in ("torch", "docling"):
            assert "ModuleNotFoundError" in inside(f"import {package}").stderr
    finally:
        compose("down", "-t", "2", check=False)
