"""Exercise the runtime controls without touching the user's desktop or startup folder."""

import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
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
            "can_shutdown": False,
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
def test_setup_creates_desktop_once_and_respects_removal(isolated, monkeypatch):
    open_app = Mock()
    monkeypatch.setattr(startup, "launch", open_app)
    monkeypatch.setattr(sys, "argv", ["pids.startup", "setup", "--no-schedule"])
    startup.main()
    open_app.assert_called_once_with(open_browser=True, no_schedule=True)
    desktop = isolated.desktop
    assert desktop.is_file() and not isolated.login.exists() and not isolated.parked.exists()
    original = desktop.read_bytes(), desktop.stat().st_mtime_ns
    startup.setup()
    assert original == (desktop.read_bytes(), desktop.stat().st_mtime_ns)
    assert list(desktop.parent.iterdir()) == [desktop]
    # A manual deletion in Explorer is respected even when the environment is rebuilt.
    desktop.unlink()
    startup.setup()
    assert not desktop.exists()
    open_app.assert_called_with(open_browser=True, no_schedule=False)
    assert open_app.call_count == 3
    startup.manage("desktop")
    assert desktop.exists()
    startup.manage("remove-desktop")
    startup.setup()
    assert not desktop.exists() and not isolated.login.exists() and not isolated.parked.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Shell Link integration")
def test_setup_adopts_existing_desktop_without_changing_login(isolated, monkeypatch):
    # Simulate a previous release with a working shortcut and no installation record.
    startup.manage("desktop")
    (marker,) = isolated.parked.parent.glob("desktop-*.initialized")
    marker.unlink()
    original = isolated.desktop.read_bytes(), isolated.desktop.stat().st_mtime_ns
    monkeypatch.setattr(startup, "launch", Mock())
    for action in ("enable", "disable"):
        before = startup.manage(action)
        link = isolated.login if before["enabled"] else isolated.parked
        unchanged = link.read_bytes(), link.stat().st_mtime_ns
        startup.setup()
        assert original == (isolated.desktop.read_bytes(), isolated.desktop.stat().st_mtime_ns)
        assert startup.manage("status") == before
        assert unchanged == (link.read_bytes(), link.stat().st_mtime_ns)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Shell Link integration")
def test_setup_keeps_foreign_desktop_warns_and_retries(isolated, monkeypatch, capsys):
    open_app = Mock()
    monkeypatch.setattr(startup, "launch", open_app)
    # A sign-in link at the desktop path must never be treated as our desktop link.
    startup.manage("enable")
    isolated.desktop.parent.mkdir()
    isolated.login.rename(isolated.desktop)
    original = isolated.desktop.read_bytes()
    startup.setup()
    open_app.assert_called_once_with(open_browser=True, no_schedule=False)
    assert "同名捷徑" in capsys.readouterr().err
    assert isolated.desktop.read_bytes() == original
    isolated.desktop.unlink()
    startup.setup()
    assert isolated.desktop.is_file()
    assert not isolated.login.exists() and not isolated.parked.exists()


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


ORIGIN = "http://127.0.0.1:8765"


@pytest.fixture
def local_server(isolated):
    stop = Mock()
    app = api.create_app(request_shutdown=stop)
    with TestClient(
        app,
        base_url=ORIGIN + "/api/v1/",
        client=("127.0.0.1", 50000),
        headers={"Origin": ORIGIN},
    ) as http:
        yield http, stop


def test_unmanaged_server_has_no_exit_control(client):
    assert client.get("startup").json()["can_shutdown"] is False
    assert client.post("shutdown", json={"confirm": True}).status_code == 403


def test_shutdown_requires_confirmation_from_local_app(local_server):
    http, stop = local_server
    assert http.get("startup").json()["can_shutdown"] is True
    # With the SPA catch-all mounted, an unknown GET under /api returns 404.
    assert http.get("shutdown").status_code in (404, 405)
    for value in [
        {},
        {"confirm": False},
        {"confirm": 1},
        {"confirm": "true"},
        {"confirm": True, "pid": 1},
    ]:
        assert http.post("shutdown", json=value).status_code == 422
    for headers in [
        {"Origin": ""},
        {"Origin": "http://127.0.0.1:9999"},
        {"Origin": "https://elsewhere.example"},
        {"Sec-Fetch-Site": "cross-site"},
    ]:
        assert http.post("shutdown", headers=headers, json={"confirm": True}).status_code == 403
    with TestClient(
        api.create_app(request_shutdown=stop),
        client=("192.0.2.1", 50000),
        base_url=ORIGIN + "/api/v1/",
    ) as remote:
        assert (
            remote.post("shutdown", headers={"Origin": ORIGIN}, json={"confirm": True}).status_code
            == 403
        )
    stop.assert_not_called()


def test_shutdown_waits_for_scheduler_and_preserves_login(local_server, monkeypatch):
    http, stop = local_server
    entered, release, done = threading.Event(), threading.Event(), threading.Event()

    def work(conn):
        entered.set()
        release.wait(timeout=5)
        done.set()

    monkeypatch.setattr(jobs, "tick", work)
    manage = Mock(
        return_value={"enabled": True, "installed": True, "supported": True, "detail": ""}
    )
    monkeypatch.setattr(startup, "manage", manage)
    try:
        assert http.put("startup", json={"resident": True}).json()["resident"]
        assert entered.wait(3)
        assert http.post("shutdown", json={"confirm": True}).status_code == 409
        stop.assert_not_called()
        assert http.get("startup").json()["resident"]
    finally:
        release.set()
    assert done.wait(3)
    assert not http.get("status").json()["busy"]
    response = http.post("shutdown", json={"confirm": True})
    assert response.status_code == 202 and response.json()["message"]
    state = http.get("startup").json()
    assert not state["resident"] and not state["can_shutdown"] and state["enabled"]
    assert http.post("shutdown", json={"confirm": True}).status_code == 409
    assert http.put("startup", json={"resident": True}).status_code == 409
    assert http.post("sync").status_code == 409
    assert all(call.args == ("status",) for call in manage.call_args_list)
    stop.assert_called_once_with()


def test_shutdown_does_not_interrupt_unlocked_http_writes(local_server, monkeypatch):
    http, stop = local_server
    started, finish = threading.Event(), threading.Event()

    def backup(conn):
        started.set()
        finish.wait(timeout=5)
        return "demo.sqlite3"

    monkeypatch.setattr(db, "backup", backup)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(http.post, "backup")
        try:
            assert started.wait(3)
            assert http.post("shutdown", json={"confirm": True}).status_code == 409
            stop.assert_not_called()
        finally:
            finish.set()
        assert result.result().status_code == 200
    assert http.post("shutdown", json={"confirm": True}).status_code == 202
    stop.assert_called_once_with()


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


@pytest.mark.parametrize("no_schedule", [False, True])
def test_launch_cold_then_reuse(isolated, monkeypatch, no_schedule):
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
    launch.launch(open_browser=False, no_schedule=no_schedule)
    assert not browser.called
    launch.launch(open_browser=True)
    spawn.assert_called_once()
    command = [str(pythonw), "-X", "utf8", "-m", "pids", "serve"]
    assert spawn.call_args.args[0] == command + (["--no-schedule"] if no_schedule else [])
    browser.assert_called_once_with(launch.URL)
