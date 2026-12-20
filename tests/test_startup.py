"""Exercise two independent switches without touching the user's desktop or startup folder."""

import json
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from pids import api, credentials, db, jobs, launch, startup


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    root = tmp_path / "測試 空間"
    monkeypatch.setattr(db, "ROOT", root)
    monkeypatch.setenv("PULSAR_DATA", str(root / "data"))
    monkeypatch.setattr(credentials, "load", lambda: None)
    monkeypatch.setattr(jobs, "tick", lambda conn: pytest.fail("unexpected work"))
    paths = startup.Locations(*(root / name / startup.NAME for name in ["login", "off", "desk"]))
    monkeypatch.setattr(startup, "locations", lambda: paths)
    dist = root / "web" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").touch()
    return paths


@pytest.fixture
def client(isolated):
    with TestClient(api.create_app(), base_url="http://127.0.0.1:8765/api/v1/") as http:
        yield http


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Shell Link integration")
def test_windows_shortcuts(isolated, client):
    # Real COM and the API worker thread, with all destinations redirected to a temporary folder.
    paths = isolated
    assert not client.get("startup").json()["installed"]
    startup.manage("desktop")
    startup.manage("desktop")
    assert paths.desktop.exists() and not paths.login.exists()
    for enabled in [True, True, False, False, True]:
        response = client.put("startup", json={"enabled": enabled})
        assert response.status_code == 200, response.text
        assert response.json() == {
            "enabled": enabled,
            "installed": True,
            "supported": True,
            "resident": False,
            "detail": "",
        }
        assert paths.login.exists() == enabled
        assert paths.parked.exists() != enabled
    assert not client.delete("startup").json()["installed"]
    assert paths.desktop.exists() and not paths.login.exists()
    assert not client.delete("startup").json()["installed"]
    assert not client.put("startup", json={"enabled": False}).json()["installed"]
    startup.manage("enable")
    startup.manage("disable")
    assert not client.delete("startup").json()["installed"]
    assert not paths.parked.exists()
    startup.manage("remove-desktop")
    assert not paths.desktop.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Shell Link integration")
def test_refuse_to_overwrite_foreign_link(isolated, client):
    startup.manage("desktop")
    isolated.login.parent.mkdir()
    isolated.desktop.rename(isolated.login)
    original = isolated.login.read_bytes()
    assert not client.get("startup").json()["supported"]
    assert client.put("startup", json={"enabled": True}).status_code == 422
    assert client.delete("startup").status_code == 422
    assert isolated.login.read_bytes() == original


def test_scheduler_pause_during_job_and_resume(client, monkeypatch):
    started, release, again = threading.Event(), threading.Event(), threading.Event()
    calls = []

    def job(conn):
        calls.append(1)
        if len(calls) == 1:
            started.set()
            release.wait(timeout=5)
        else:
            again.set()

    monkeypatch.setattr(jobs, "tick", job)
    initial = client.get("startup").json()
    assert not initial["resident"]
    try:
        assert client.put("startup", json={"resident": True}).json()["resident"]
        assert started.wait(timeout=3)
        assert client.put("startup", json={"resident": False}).json() == initial
        assert client.get("status").json()["busy"]
        assert client.get("health").json() == {"service": "Pulsar", "instance": launch.instance()}
        assert client.put("startup", json={"resident": True}).json()["resident"]
    finally:
        release.set()
    assert again.wait(timeout=3)
    assert len(calls) == 2
    assert not client.put("startup", json={"resident": False}).json()["resident"]


def test_control_requires_strict_request_and_local_origin(client):
    for invalid in [
        {},
        {"enabled": "false"},
        {"enabled": 1},
        {"resident": None},
        {"resident": True, "enabled": True},
        {"enabled": True, "path": "anything"},
    ]:
        assert client.put("startup", json=invalid).status_code == 422
    headers = {"Origin": "https://elsewhere.example"}
    assert client.put("startup", headers=headers, json={"enabled": True}).status_code == 403
    assert client.delete("startup", headers=headers).status_code == 403
    assert "startup" not in client.get("config").json()


def test_nondefault_port_never_changes_login(isolated):
    with TestClient(api.create_app(port=9999), base_url="http://127.0.0.1:9999/api/v1/") as client:
        state = client.get("startup").json()
        assert not state["supported"] and state["detail"]
        assert client.put("startup", json={"enabled": True}).status_code == 422
        assert client.delete("startup").status_code == 422
        assert not isolated.login.exists()


def test_probe_rejects_redirects_and_other_instances(monkeypatch):
    connection = Mock()
    monkeypatch.setattr(launch, "HTTPConnection", lambda *a, **kw: connection)
    response = connection.getresponse.return_value
    response.status = 302
    with pytest.raises(ValueError):
        launch.ready()
    response.status = 200
    response.read.return_value = json.dumps({"service": "Pulsar", "instance": "other"})
    with pytest.raises(ValueError):
        launch.ready()
    connection.request.side_effect = ConnectionRefusedError
    assert not launch.ready()


def test_launch_cold_then_reuse(isolated, monkeypatch):
    pythonw = db.ROOT / "pythonw.exe"
    pythonw.touch()
    child = Mock()
    child.poll.return_value = None
    spawn, browser = Mock(return_value=child), Mock()
    monkeypatch.setattr(launch, "PYTHONW", pythonw)
    monkeypatch.setattr(launch, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(
        launch, "subprocess", SimpleNamespace(Popen=spawn, DEVNULL=-3, CREATE_NO_WINDOW=0)
    )
    monkeypatch.setattr(launch.os, "startfile", browser, raising=False)
    monkeypatch.setattr(launch, "ready", Mock(side_effect=[False, False, True, True]))
    launch.launch(open_browser=False)
    assert not browser.called
    launch.launch(open_browser=True)
    spawn.assert_called_once()
    assert spawn.call_args.args[0] == [str(pythonw), "-X", "utf8", "-m", "pids", "serve"]
    browser.assert_called_once_with(launch.URL)
