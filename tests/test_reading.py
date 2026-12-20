import os
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from pids import ai, api, chinese, credentials, db, jobs, library, reports, sources, translate
from pids.schema import WEEK, Candidate, now


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("PULSAR_DATA", str(tmp_path))
    monkeypatch.setattr(credentials, "load", lambda: None)
    monkeypatch.setattr(sources, "collect", lambda *a: [])
    with TestClient(api.create_app(), base_url="http://127.0.0.1:8765/api/v1/") as client:
        yield client


def sample(key="example", **kwargs):
    values = {
        "key": key,
        "kind": "paper",
        "title": "Volleyball tracking",
        "url": "https://arxiv.org/abs/2510.12345v1",
        "excerpt": "The authors introduce a new method for tracking volleyball players in a crowded scene.",
        "published": now() - timedelta(hours=6),
    }
    return Candidate(**(values | kwargs))


def test_narrative_and_search_reindex(app):
    with db.connect() as conn:
        library.ingest(conn, "arXiv", [sample()])
    row = app.get("items", params={"topic": "電腦視覺"}).json()["items"][0]
    assert "排球" in row["summary"]
    assert "The authors" not in row["summary"]
    assert "The authors" in row["excerpt"]
    preview = app.post("reports").json()
    assert "The authors" not in preview["markdown"]
    assert "Volleyball tracking" in preview["markdown"]
    assert app.get("items", params={"q": "排球"}).json()["total"] == 1
    app.put("topics/2", json={"enabled": False}).raise_for_status()
    assert app.get("items", params={"topic": "電腦視覺"}).json()["total"] == 0
    app.put("topics/2", json={"enabled": True}).raise_for_status()
    assert app.get("items", params={"topic": "電腦視覺"}).json()["total"] == 1
    assert app.get("items", params={"q": "volleyball"}).json()["total"] == 1


def test_traditional_language():
    assert "軟體" in chinese.traditional("软件")
    assert not translate.acceptable(
        "一則消息 Here is a complete paragraph in English about a topic."
    )
    assert "球員" in translate.lines(["球员移动的方向"])[0]
    assert "▁" not in translate.normalize("▁球員移動")
    sentence, names = translate.protect("Use Q-Gated Attention and VLA for player tracking.")
    assert "Q-Gated Attention" in names.values()
    assert "球員追蹤" in names.values()
    assert "VLA" not in sentence


def test_install_detects_corrupt_archive(app):
    target = db.folder() / "models"
    target.mkdir()
    (target / "en_zh.argosmodel").write_bytes(b"test data")
    with pytest.raises(ValueError, match="校驗"):
        translate.install()
    assert not translate.target().exists()


def test_x_is_opt_in_and_private(app, monkeypatch):
    cfg = app.post(
        "sources", json={"kind": "x", "name": "X example", "url": "https://x.com/example"}
    ).json()
    assert cfg["enabled"] is False

    def reject_x(src, *args):
        assert src.kind != "x"
        return []

    monkeypatch.setattr(sources, "collect", reject_x)
    assert app.post("sync").json() == {"count": 0, "success": 13, "failures": []}
    x = sample(
        "x:1",
        url="https://x.com/example/status/1",
        kind="discovery",
        title="@example 在 X 分享",
        event_type="shared",
        tags=["computer vision"],
        meta={"network": "x"},
        links=["https://arxiv.org/pdf/2510.12345"],
        excerpt="社群線索",
    )
    old = ai.summarize

    def no_x(item, *args):
        assert item["meta"].get("network") != "x"
        return old(item, *args)

    monkeypatch.setattr(ai, "summarize", no_x)
    with db.connect() as conn:
        library.ingest(conn, "X", [x])
        d = reports.generate(conn, now() - WEEK, now())
        assert d["items"][0]["kind"] == "discovery" and "X" in d["items"][0]["summary"]
        library.ingest(conn, "arXiv", [sample()])
        d = reports.generate(conn, now() - WEEK, now())
        assert d["count"] == 1
        assert d["items"][0]["kind"] == "paper"
        assert x.url in d["items"][0]["links"]


def test_credentials_are_local(app, monkeypatch):
    monkeypatch.setenv("X_BEARER_TOKEN", "")
    assert app.put("secrets", json={"X_BEARER_TOKEN": "dummy-test-key"}).json()["X_BEARER_TOKEN"]
    assert credentials.values()["X_BEARER_TOKEN"] == "dummy-test-key"
    assert "dummy-test-key" not in app.get("config").text
    if os.name == "nt":
        assert b"dummy-test-key" not in credentials.path().read_bytes()
    else:
        assert credentials.path().stat().st_mode & 0o077 == 0
    assert not app.put("secrets", json={"X_BEARER_TOKEN": ""}).json()["X_BEARER_TOKEN"]


def test_changed_source_resets_cached_analysis(app):
    with db.connect() as conn:
        library.ingest(conn, "arXiv", [sample()])
        reports.generate(conn, now() - WEEK, now())
        assert conn.execute("SELECT analysis FROM events").fetchone()[0]
        library.ingest(
            conn,
            "arXiv",
            [
                sample(
                    excerpt="Different and much more detailed description of research in another field of computer vision. "
                    * 2
                )
            ],
        )
        assert conn.execute("SELECT analysis FROM events").fetchone()[0] is None
        assert library.query(conn, q="another field")["total"] == 1


def test_hourly_sources_and_daily_cutoff(app):
    with db.connect() as conn:
        stamp = now().replace(hour=8, minute=30)
        jobs.sync(conn, stamp=stamp)
        assert jobs.sync(conn, stamp=stamp + timedelta(minutes=5), due=True)["success"] == 0
        assert jobs.sync(conn, stamp=stamp + timedelta(minutes=30), due=True)["success"] == 13
        assert jobs.sync(conn, stamp=stamp + timedelta(minutes=40), due=True)["success"] == 0
