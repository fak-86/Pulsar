"""Verify that shutting down the local API actually ends its owning process."""

import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager

import httpx
import pytest

from pids import db, launch


@contextmanager
def local_server():
    # A fresh port for each launch avoids waiting for Windows to release old TCP connections.
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    assert port != 8765
    origin = f"http://127.0.0.1:{port}"
    command = [
        sys.executable,
        "-X",
        "utf8",
        "-m",
        "pids",
        "serve",
        "--no-schedule",
        "--port",
        str(port),
    ]
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
    with subprocess.Popen(command, cwd=db.ROOT, creationflags=flags) as process:
        try:
            with httpx.Client(
                base_url=f"{origin}/api/v1/", headers={"Origin": origin}, trust_env=False
            ) as client:
                deadline = time.monotonic() + 45
                while time.monotonic() < deadline:
                    assert process.poll() is None, "Pulsar exited during startup"
                    try:
                        health = client.get("health", timeout=httpx.Timeout(5, connect=0.25))
                    except (httpx.ConnectError, httpx.ConnectTimeout):
                        time.sleep(0.1)
                        continue
                    assert health.json() == {"service": "Pulsar", "instance": launch.instance()}
                    break
                else:
                    pytest.fail("Pulsar did not start in time")
                yield client, process, port
        finally:
            if process.poll() is None:
                # The Windows venv launcher and interpreter share this private process group.
                try:
                    if sys.platform == "win32":
                        process.send_signal(signal.CTRL_BREAK_EVENT)
                    else:
                        process.terminate()
                    process.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    process.kill()
                    process.wait(timeout=5)


def test_shutdown_exits_and_restarts_with_same_data(tmp_path, monkeypatch):
    monkeypatch.setenv("PULSAR_DATA", str(tmp_path))
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    for restarting in (False, True):
        with local_server() as (client, process, port):
            state = client.get("startup").raise_for_status().json()
            assert state["can_shutdown"] is True and state["resident"] is False
            if restarting:
                assert client.get("settings").raise_for_status().json()["daily_time"] == "08:15"
            else:
                client.put("settings", json={"daily_time": "08:15"}).raise_for_status()
            response = client.post("shutdown", json={"confirm": True})
            assert response.status_code == 202
            message = response.json()["message"]
            assert isinstance(message, str) and message.strip()
            assert process.wait(timeout=15) == 0
            with socket.socket() as probe:
                probe.settimeout(0.5)
                assert probe.connect_ex(("127.0.0.1", port)) != 0
