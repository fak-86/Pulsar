"""End-to-end tests with deterministic feeds and isolated SQLite stores. Never send anything."""

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from pids import api, credentials, db, jobs, library, notify, ranking, reports, sources
from pids.schema import DAY, TZ, WEEK, Candidate, Settings, iso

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
    assert "較早發布" in issue["markdown"] and "新版發布" in issue["markdown"]
    assert reports.publish(database, END + WEEK)["count"] == 0


def test_older_project_is_introduced_once(database):
    jobs.sync(database)

    def project(key, stars, age):
        created = END - age * DAY
        return event(
            key,
            kind="repo",
            event_type="created",
            published=created,
            title="Volleyball " + key,
            url="https://github.com/demo/" + key,
            meta={"stars": stars},
        )

    insert(database, project("steady", 40, 200), project("few", 5, 200), project("old", 90, 500))
    database.execute("UPDATE events SET collected=?", (iso(END - DAY),))
    assert [i["key"] for i in reports.generate(database, END - WEEK, END)["items"]] == ["steady"]
    issue = reports.publish(database, END)
    assert [i["key"] for i in issue["items"]] == ["steady"]
    assert "第一次介紹給你" in issue["markdown"] and "建立" in issue["markdown"]
    database.execute("UPDATE events SET collected=?", (iso(END + DAY),))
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
    # Automatic runs never repeat a period, but pressing send always delivers.
    assert reports.send_digest(database, latest, "discord", automatic=True) == "此期已送出"
    assert len(calls) == 2
    assert reports.send_digest(database, latest, "discord") == "已再次送出"
    assert len(calls) == 3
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


def test_learning_starts_small_and_grows(database):
    insert(database, event())
    library.feedback(database, 1, {"rating": "useful"})
    topics = db.configs(database, "topics")
    taste = library.learning(database, topics)
    assert taste == {"電腦視覺": 0.2, ("kind", "paper"): 0.2}
    # A title word counts once two items agree on it.
    insert(database, event("b", title="Volleyball referee"), event("c", title="Volleyball coach"))
    library.feedback(database, 2, {"saved": True})
    taste = library.learning(database, topics)
    assert taste["電腦視覺"] == 0.33 and taste[("word", "volleyball")] == 0.33
    assert ("word", "referee") not in taste
    item = library.query(database, item_id=3)["items"][0]
    plain = dict(item)
    ranking.score(plain, topics, db.settings(database), {})
    assert item["score"] == round(plain["score"] + 0.82, 2)
    assert "喜好" not in item["reason"] and "屬於你追蹤的「電腦視覺」" in item["reason"]


def test_saving_counts_as_interest(database):
    insert(database, event(), event("b"))
    library.feedback(database, 1, {"saved": True})
    library.feedback(database, 2, {"later": True})
    topics = db.configs(database, "topics")
    # The reading list says nothing about taste, so only the saved item counts.
    assert library.learning(database, topics)["電腦視覺"] == 0.2
    library.feedback(database, 1, {"saved": False})
    assert not library.learning(database, topics)


def test_news_leads_with_announcements_outside_any_topic(database):
    titles = ["Introducing Model 9", "How Acme uses Model 9", "Voice 2 is available", "Meet Orbit"]
    insert(
        database,
        *[
            event(f"n{i}", kind="news", title=t, excerpt="", published=END - DAY * (i + 1))
            for i, t in enumerate(titles)
        ],
        event("paper"),
    )
    digest = reports.generate(database, END - WEEK, END)
    # One source gives at most two, and a launch beats a customer story.
    assert [(i["key"], i["section"]) for i in digest["items"]] == [
        ("n0", "新聞"),
        ("n2", "新聞"),
        ("paper", "電腦視覺"),
    ]
    assert [s["topic"] for s in digest["sections"]] == ["新聞", "電腦視覺"]
    assert digest["markdown"].index("一分鐘看完") < digest["markdown"].index("## 新聞")
    db.put(database, "settings", {"news_limit": 0})
    assert reports.generate(database, END - WEEK, END)["count"] == 1


def test_editor_chooses_and_overview_covers_the_whole_week(database, monkeypatch):
    insert(
        database,
        *[event(f"p{n}", title=f"Volleyball study {n}") for n in range(30)],
        *[event(f"r{n}", kind="repo", title=f"Volleyball app {n}") for n in range(30)],
    )
    offers, weeks = [], []

    def choose(offered, limit, settings, conn, kind):
        offers.append(offered)
        return [[len(offered) - 1, "把球賽變成動畫。"], [99, "不存在"], [0, ""]]

    def overview(name, entries, total, settings, conn):
        weeks.append((name, len(entries), total))
        terms = [{"term": "POMDP", "meaning": "資訊不完整時做決定的方法"}]
        return {"events": ["大家都在做排球分析。"], "terms": terms}

    monkeypatch.setattr(reports.ai, "choose", choose)
    monkeypatch.setattr(reports.ai, "overview", overview)
    digest = reports.generate(database, END - WEEK, END)
    # Papers and projects are both on offer, and an unusable position is ignored.
    assert len(offers) == 1 and {i["kind"] for i in offers[0]} == {"paper", "repo"}
    picked = [offers[0][-1]["key"], offers[0][0]["key"]]
    assert [i["key"] for i in digest["items"]] == picked
    # The editor's sentence replaces the keyword explanation, which remains the fallback.
    assert digest["items"][0]["reason"] == "把球賽變成動畫。"
    assert digest["items"][1]["reason"].startswith("屬於你追蹤的「電腦視覺」")
    assert "**為什麼推薦**　把球賽變成動畫。" in digest["markdown"]
    # All 60 collected items are behind the overview, not only the two chosen.
    assert weeks == [("電腦視覺", 60, {"paper": 30, "repo": 30})]
    assert "60 則情報" in digest["sections"][0]["basis"]
    assert "- **POMDP**：資訊不完整" in digest["markdown"]
    _opening, week, *items = reports.posts(digest, db.settings(database))
    assert week[0] is None and "本週大事" in week[1] and "||資訊不完整時做決定的方法||" in week[1]
    assert len(items) == 2


def test_popular_finds_outside_the_topics_need_an_editor(database, monkeypatch):
    def project(key, stars, **values):
        meta = {"stars": stars}
        return event(
            key,
            kind="repo",
            title=f"{key} radio",
            excerpt="An LTE radio without a modem",
            meta=meta,
            **values,
        )

    insert(database, project("small", 9), project("big", 8000), project("mid", 300))
    insert(database, event("blank", kind="repo", title="Blank", excerpt="", meta={"stars": 9000}))
    # Stars can be bought, so nothing is promoted on stars alone.
    assert reports.generate(database, END - WEEK, END)["count"] == 0
    seen = []

    def choose(offered, limit, settings, conn, kind):
        seen.append((kind, [i["key"] for i in offered]))
        return [[0, "五美元晶片就能連上行動網路。"]]

    monkeypatch.setattr(reports.ai, "choose", choose)
    db.put(database, "settings", {"topic_limit": 1})
    digest = reports.generate(database, END - WEEK, END)
    assert seen == [("find", ["big", "mid"])]
    assert [(i["key"], i["kind"], reports.section_of(i)) for i in digest["items"]] == [
        ("big", "repo", "意外發現")
    ]


def test_reason_names_a_similar_liked_item_and_follows_the_item(database):
    insert(
        database,
        event("liked", title="CoWorld: world model for volleyball", published=END - 3 * WEEK),
        event("near", title="JEPath: a world model with volleyball"),
        event("far", title="Pose estimation at sea", excerpt="Boats"),
    )
    library.feedback(database, 1, {"rating": "useful"})
    digest = reports.generate(database, END - WEEK, END, official=True)
    reasons = {i["key"]: i["reason"] for i in digest["items"]}
    assert "你標過「值得讀」的〈CoWorld〉也和「排球、世界模型」有關。" in reasons["near"]
    assert "CoWorld" not in reasons["far"]
    # The library shows the same reason, and items that were never chosen have no `why`.
    found = {i["key"]: i for i in library.query(database)["items"]}
    assert found["near"]["reason"] == reasons["near"] and "why" not in found["liked"]
    db.put(database, "settings", {"learn": False})
    plain = reports.generate(database, END - WEEK, END)["items"]
    assert not any("CoWorld" in i["reason"] for i in plain)


def test_reasons_in_older_issues_are_put_in_plain_words(database):
    insert(database, event())
    digest = reports.generate(database, END - WEEK, END, official=True)
    old = [digest["items"][0] | {"reason": "前期補收 · 命中 volleyball · 相關 5 / 優先 5"}]
    database.execute("UPDATE digests SET snapshot=?", (db.dumps(old),))
    assert reports.fetch(database)["items"][0]["reason"] == "提到你關注的 volleyball。"


def test_configuration(client):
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
    assert len(client.get("topics").json()) == 5
    # Replacing every setting from a file was removed: a profile could redirect a stored key.
    assert client.get("config").status_code in (404, 405)
    assert client.put("config", json={}).status_code in (404, 405)
    assert client.post("backup").status_code == 200


def test_secrets_and_origin(client, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "")
    assert client.put("secrets", json={"GITHUB_TOKEN": "demo-private"}).json()["GITHUB_TOKEN"]
    for path in ["secrets", "settings", "status"]:
        assert "demo-private" not in client.get(path).text
    assert client.put("secrets", json={"PATH": "x"}).status_code == 422
    assert client.post("sync", headers={"Origin": "https://example.org"}).status_code == 403
    assert client.get("settings", headers={"Host": "example.org"}).status_code == 400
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


def test_delete_digest(client, database):
    insert(database, event())
    old = reports.publish(database, END)
    new = reports.publish(database, END, True)
    archive = db.folder() / "digests"
    assert len(list(archive.glob("*.md"))) == 2
    assert client.delete(f"digests/{old['id']}").status_code == 204
    assert [d["version"] for d in client.get("digests").json()] == [2]
    assert client.get(f"digests/{old['id']}").status_code == 404
    assert client.delete(f"digests/{old['id']}").status_code == 404
    assert [p.name for p in archive.glob("*.md")] == [reports.archived(new).name]
    # The issue's events become available to whatever issue is produced next.
    assert client.delete(f"digests/{new['id']}").status_code == 204
    assert client.get("digests/latest").json() is None
    assert not database.execute("SELECT count(*) FROM included").fetchone()[0]
    assert not list(archive.glob("*.md"))
    assert reports.publish(database, END)["count"] == 1


def test_opening_an_item_writes_its_brief_once(client, database, monkeypatch):
    insert(database, event("a"), event("b"))
    calls = []

    def summarize(item, settings, projects, conn):
        calls.append(item["key"])
        if item["key"] == "b":
            return {**library.basic(item), "error": "額度不足"}
        details = {"這次有什麼不同": "擋住時也認得出是誰。"}
        return {"summary": "電腦跟得上球員。", "basis": "全文", "details": details, "terms": []}

    monkeypatch.setattr(api.ai, "summarize", summarize)
    # Nothing is asked of a model until AI is enabled.
    assert client.post("items/1/brief").json()["details"] == {} and not calls
    source = {"id": "nvidia", "kind": "nvidia", "model": "m"}
    db.put(
        database,
        "settings",
        {"ai_mode": "enabled", "ai_sources": [source], "ai_order": ["nvidia"]},
    )
    assert client.get("items/1").json()["writable"] and not calls
    assert client.post("items/1/brief").json()["summary"] == "電腦跟得上球員。"
    assert client.post("items/1/brief").json()["details"]["這次有什麼不同"]
    assert calls == ["a"] and not client.get("items/1").json()["writable"]
    assert library.query(database, q="認得出是誰")["total"] == 1
    # A failure is reported and not kept, so opening the item again retries.
    assert client.post("items/2/brief").json()["error"] == "額度不足"
    assert client.get("items/2").json()["writable"]
    assert client.post("items/99/brief").status_code == 404


def test_translated_excerpt_is_kept_without_replacing_the_title(client, database, monkeypatch):
    insert(database, event("a"))
    runs = []

    def lines(texts):
        runs.append(texts)
        return ["球員追蹤的新方法。" for _ in texts]

    monkeypatch.setattr(api.translate, "cached_lines", lambda *a: lines(a[-1]))
    first = client.get("items/1").json()
    assert "機器翻譯" in first["basis"] and first["display_title"] == ""
    assert client.get("items/1").json()["basis"] == first["basis"] and len(runs) == 1
