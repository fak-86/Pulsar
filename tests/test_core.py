"""End-to-end tests with deterministic feeds and isolated SQLite stores. Never send anything."""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from pids import api, credentials, db, jobs, library, notify, reports, sources
from pids.schema import DAY, TZ, WEEK, Candidate, Settings, iso, now

END = datetime(2026, 12, 20, 20, tzinfo=TZ)


@pytest.fixture
def database(monkeypatch, tmp_path):
    monkeypatch.setenv("PULSAR_DATA", str(tmp_path))
    monkeypatch.setattr(credentials, "load", lambda: None)
    monkeypatch.setattr(notify, "send", lambda *a: pytest.fail("unexpected delivery"))
    monkeypatch.setattr(sources, "collect", lambda *a: [])
    db.initialize()
    with db.connect() as conn:
        yield conn


@pytest.fixture
def client(database):
    with TestClient(api.create_app(), base_url="http://127.0.0.1:8765/api/v1/") as c:
        yield c


def event(key="sample", **changes):
    return Candidate(
        **(
            {
                "key": key,
                "title": "Volleyball 電腦視覺 - Tracking",
                "kind": "paper",
                "published": END - DAY,
                "url": "https://example.org/" + key,
                "excerpt": "球員遮擋與視覺研究",
            }
            | changes
        )
    )


def insert(conn, *records):
    with db.transaction(conn):
        return library.ingest(conn, "demo", records)


def test_calendar():
    cfg = Settings()
    assert cfg.cutoff(END) == END
    assert cfg.cutoff(END - timedelta(microseconds=1)) == END - WEEK
    assert cfg.cutoff(END, False) == END.replace(hour=9)
    assert Settings(weekday=0).cutoff(END) == END - 6 * DAY


def test_seed_only_once(client, database):
    assert len(client.get("sources").json()) == 13
    topics = client.get("topics").json()
    assert [t["name"] for t in topics] == ["AI Agent", "電腦視覺", "Physical AI", "開源工具"]
    for t in topics:
        assert client.delete("topics/" + str(t["id"])).status_code == 204
    db.initialize()
    assert client.get("topics").json() == []


@pytest.mark.parametrize("query", ["cs.AI,cs.CV,cs.CL,cs.LG,eess.AS", "", "cs.LG,cs.CV"])
def test_upgrade_arxiv_preset_once(database, query):
    def current():
        return next(s for s in db.configs(database, "sources") if s.kind == "arxiv")

    # Version 3 changes data only. Recreate the previous source and its sync record.
    source = current()
    source.query = query
    source.interval_hours = 48
    source.enabled = False
    db.save(database, "sources", source)
    database.execute("INSERT INTO health(id,last_success) VALUES(?,?)", (source.id, iso(END)))
    database.execute("PRAGMA user_version=2")
    db.initialize()
    upgraded = current()
    custom = query == "cs.LG,cs.CV"
    expected = query if custom or not query else sources.arxiv.DEFAULT_CATEGORIES
    assert upgraded == source.model_copy(update={"query": expected})
    health = database.execute("SELECT last_success FROM health WHERE id=?", (source.id,)).fetchone()
    assert (health and health[0]) == (iso(END) if custom else None)

    # Deliberately reverting to the former five categories must survive a restart.
    db.save(database, "sources", source)
    db.initialize()
    assert current() == source


def test_robotics_paper_in_physical_ai_digest(database, monkeypatch):
    source = next(s for s in db.configs(database, "sources") if s.kind == "arxiv")
    feed = b"""<feed xmlns="http://www.w3.org/2005/Atom"
        xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">
        <opensearch:totalResults>1</opensearch:totalResults>
        <entry><title>Sim-to-real transfer for VLA policies</title>
        <id>https://arxiv.org/abs/2612.01234v1</id>
        <published>2026-12-19T00:00:00Z</published>
        <category term="cs.RO"/><summary>Robot manipulation.</summary></entry></feed>"""
    monkeypatch.setattr(sources.arxiv, "_page", lambda url: feed)
    papers = sources.arxiv.papers(source, END - WEEK)
    assert library.ingest(database, source.name, papers) == 1
    assert library.ingest(database, source.name, papers) == 0
    (item,) = reports.generate(database, END - WEEK, END)["items"]
    assert item["topics"] == ["Physical AI"]
    assert item["tags"] == ["cs.RO"]


def test_sync_error_semantics(database, monkeypatch):
    def collect(src, *a):
        if src.name == "OpenAI":
            return [event()]
        raise sources.SourceError("測試錯誤")

    monkeypatch.setattr(sources, "collect", collect)
    first = jobs.sync(database)
    assert first["count"] == 1 and first["success"] == 1 and len(first["failures"]) == 12
    assert jobs.sync(database)["count"] == 0
    d = reports.publish(database, END)
    assert d["status"] == "partial" and d["count"] == 1
    assert "部分來源缺漏" in d["markdown"]
    monkeypatch.setattr(
        sources, "collect", lambda *a: collect(type("Other", (), {"name": "other"}))
    )
    jobs.sync(database)
    failed = reports.publish(database, END + WEEK)
    assert failed["status"] == "failed"
    assert "蒐集失敗" in failed["markdown"] and "沒有符合" not in failed["markdown"]


def test_window_merging_immutable(database):
    jobs.sync(database)
    insert(
        database,
        event(
            "first",
            published=END - WEEK,
            kind="news",
            links=["https://arxiv.org/pdf/2412.01234", "https://github.com/a/b"],
        ),
        event("paper", url="https://arxiv.org/abs/2412.01234v1"),
        event("repo", kind="repo", url="https://github.com/A/b"),
        event("next", published=END),
        event("unknown", published=None),
        event("unrelated", title="Volleyball 電腦視覺 - Tracking"),
    )
    assert reports.generate(database, END - WEEK, END)["count"] == 2
    assert not reports.history(database)
    orig = reports.publish(database, END)
    assert orig["status"] == "ok" and orig["version"] == 1 and orig["count"] == 2
    assert "github.com" in orig["markdown"] and "arxiv.org" in orig["markdown"]
    assert database.execute("SELECT count(*) FROM included").fetchone()[0] == 4
    assert reports.publish(database, END)["id"] == orig["id"]
    library.feedback(database, orig["items"][0]["id"], {"note": "PRIVATE", "saved": True})
    db.put(database, "settings", {"ai_provider": "mock"})
    new = reports.publish(database, END, True)
    assert new["version"] == 2 and "模擬" in new["markdown"]
    assert "PRIVATE" not in new["markdown"]
    assert reports.fetch(database, orig["id"])["markdown"] == orig["markdown"]
    assert len(list((db.folder() / "digests").glob("*.md"))) == 2
    assert [i["key"] for i in reports.publish(database, END + WEEK)["items"]] == ["next"]


def test_late_and_release(database):
    jobs.sync(database)
    insert(
        database,
        event("prior", published=END - WEEK - DAY),
        event("repo", kind="repo", event_type="created", published=END - 2 * WEEK),
        event("repo", kind="repo", event_type="release", version="2.0"),
    )
    database.execute("UPDATE events SET collected=?", (iso(END - DAY),))
    issue = reports.publish(database, END)
    assert issue["count"] == 2
    assert "前期補收" in issue["markdown"] and "新版發布" in issue["markdown"]
    assert reports.publish(database, END + WEEK)["count"] == 0


def test_ranking_filters_and_exploration(database):
    insert(
        database,
        *[event(str(i)) for i in range(10)],
        event("tool", kind="discovery", title="Show HN: New database editor", meta={"votes": 10}),
        event("other", kind="discovery", title="unrelated entertainment", meta={"votes": 10000}),
    )
    d = reports.generate(database, END - WEEK, END)
    assert d["count"] == 4 and d["items"][-1]["key"] == "tool"
    cv = db.configs(database, "topics")[1]
    cv.required = ["CPU"]
    db.save(database, "topics", cv)
    assert reports.generate(database, END - WEEK, END)["count"] == 1


def test_delivery_and_catch_up(database, monkeypatch):
    calls = []
    monkeypatch.setattr(notify, "send", lambda *a: calls.append(a))
    db.put(database, "settings", {"discord_enabled": True, "gmail_enabled": True})
    jobs.tick(database, END - DAY)
    assert not calls
    result = jobs.tick(database, END + WEEK)
    # Settings saved before Gmail was removed still load, and only Discord sends.
    assert len(result["published"]) == 2 and len(calls) == 2
    assert {call[0] for call in calls} == {"discord"}
    jobs.tick(database, END + WEEK + timedelta(minutes=5))
    latest = reports.publish(database, END + WEEK, True)
    assert reports.send_digest(database, latest, "discord") == "此期已送出"
    assert len(calls) == 2
    assert "gmail_enabled" not in db.settings(database).model_dump()


def test_delivery_failed_requires_manual_retry(database, monkeypatch):
    def failed(*a):
        raise ValueError("test")

    monkeypatch.setattr(notify, "send", failed)
    with pytest.raises(ValueError):
        reports.deliver(database, "discord", "x", "y", "z")
    monkeypatch.setattr(notify, "send", lambda *a: None)
    assert reports.deliver(database, "discord", "x", "y", "z", True) == "請手動重試"
    assert reports.deliver(database, "discord", "x", "y", "z") == "已送出"


def test_feedback_dates_search_and_versions(client, database):
    insert(
        database,
        event("a", version="v1"),
        event("a", version="v2", event_type="revision", published=END),
        event("b", title="資料庫工具", excerpt="Testing"),
    )
    for word in ["電腦", "球員遮擋", "Volleyball", "遮擋 tracking", "視覺", "volley"]:
        assert client.get("items", params={"q": word}).json()["total"] == 1
    assert client.get("items?start=2026-12-20&end=2026-12-20").json()["total"] == 1
    assert client.get("items?start=2026-12-21&end=2026-12-20").status_code == 422
    assert client.get("items?page=2&size=1").json()["items"][0]["key"] == "b"
    assert client.get("items/1").json()["version"] == "v2"
    assert len(client.get("items/1").json()["events"]) == 2
    assert (
        client.put("items/1/feedback", json={"saved": True, "rating": "useful"}).status_code == 200
    )
    assert client.put("items/1/feedback", json={"note": "中文", "read": True}).json()["saved"]
    assert client.get("status").json()["unread"] == 1
    assert client.get("items?saved=true").json()["total"] == 1
    assert client.get("items?topic=電腦視覺").json()["total"] == 1
    assert client.get("items/999").status_code == 404
    assert client.put("items/1/feedback", json={"rating": "unknown"}).status_code == 422
    assert (
        client.post("misses", json={"url": "https://example.com/a", "note": "漏報"}).status_code
        == 201
    )
    assert client.get("misses").json()[0]["note"] == "漏報"
    with db.connect() as reopened:
        assert library.query(reopened, saved=True)["items"][0]["feedback"]["note"] == "中文"


def test_learning_waits(database):
    insert(database, event())
    library.feedback(database, 1, {"rating": "useful"})
    topics = db.configs(database, "topics")
    assert not library.learning(database, topics)
    database.execute("UPDATE ratings SET created=?", (iso(now() - WEEK * 5),))
    assert 0 < library.learning(database, topics)["電腦視覺"] < 1


def test_configuration_and_rollback(client):
    cfg = client.get("config").json()
    assert client.post("topics", json={"name": "新主題", "priority": 6}).status_code == 422
    key = client.post("topics", json={"name": "新主題"}).json()["id"]
    assert client.post("topics", json={"name": "新主題"}).status_code == 409
    assert client.put(f"topics/{key}", json={"priority": 4}).json()["priority"] == 4
    assert client.post("projects", json={"name": "Project"}).status_code == 201
    assert (
        client.post(
            "sources", json={"name": "RSS", "kind": "rss", "url": "https://example.org/feed"}
        ).status_code
        == 201
    )
    assert (
        client.post(
            "sources", json={"name": "RSS2", "kind": "rss", "url": "https://localhost/feed"}
        ).status_code
        == 422
    )
    assert client.put("settings", json={"weekly_time": "24:00"}).status_code == 422
    assert client.put("settings", json={"min_score": 10}).json()["min_score"] == 10
    bad = cfg | {"topics": cfg["topics"] * 2}
    assert client.put("config", json=bad).status_code == 409
    assert len(client.get("topics").json()) == 5
    assert client.put("config", json=cfg).status_code == 200
    assert len(client.get("topics").json()) == 4 and len(client.get("projects").json()) == 0
    assert client.post("backup").status_code == 200


def test_secrets_and_origin(client, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "")
    assert client.put("secrets", json={"GITHUB_TOKEN": "demo-private"}).json()["GITHUB_TOKEN"]
    for path in ["secrets", "config", "settings", "status"]:
        assert "demo-private" not in client.get(path).text
    assert client.put("secrets", json={"PATH": "x"}).status_code == 422
    assert client.post("sync", headers={"Origin": "https://example.org"}).status_code == 403
    assert client.get("config", headers={"Host": "example.org"}).status_code == 400
    assert client.post("sync", headers={"Origin": "http://127.0.0.1:8765"}).status_code == 200
    with db.exclusive():
        assert client.post("sync").status_code == 409
        assert client.get("status").json()["busy"]


def test_api_preview(client, database):
    insert(database, event())
    assert client.get("/digests/latest").json() is None
    assert client.post("sync").status_code == 200
    resp = client.post(
        "reports", json={"start": "2026-12-19", "end": "2026-12-20", "topic": "電腦視覺"}
    ).json()
    assert resp["count"] == 1 and not resp["id"]
    assert not client.get("digests").json()
    assert client.post("publish").json()["version"] == 1
    assert client.post("publish", json={"regenerate": True}).json()["version"] == 2
    assert len(client.get("digests").json()) == 2
    assert client.get("digests/latest").json()["version"] == 2
