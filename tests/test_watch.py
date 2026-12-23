"""Follow-up searches for empty library queries. No public network required."""

import json
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from pids import api, credentials, db, jobs, library, notify, reports, sources, watch
from pids.schema import DAY, TZ, WEEK, Candidate, iso, now
from pids.sources import github, lookup

END = datetime(2026, 12, 20, 20, tzinfo=TZ)


@pytest.fixture
def database(monkeypatch, tmp_path):
    monkeypatch.setenv("PULSAR_DATA", str(tmp_path))
    monkeypatch.setattr(credentials, "load", lambda: None)
    monkeypatch.setattr(notify, "send", lambda *a: pytest.fail("unexpected delivery"))
    monkeypatch.setattr(sources, "collect", lambda *a: [])
    monkeypatch.setattr(lookup, "search", lambda term: pytest.fail("unexpected search"))
    db.initialize()
    with db.connect() as conn:
        yield conn


@pytest.fixture
def client(database):
    with TestClient(api.create_app(), base_url="http://127.0.0.1:8765/api/v1/") as c:
        yield c


def found(term):
    return Candidate(
        key="url:https://example.org/" + term,
        kind="discovery",
        title=term + " toolkit",
        url="https://example.org/" + term,
        published=END,
        excerpt="Found by a follow-up search.",
    )


def test_queue_list_retry_and_remove(client):
    first = client.post("watches", json={"term": "  Gaussian   Splatting "})
    assert first.status_code == 201
    assert first.json()["term"] == "Gaussian Splatting"
    assert first.json()["status"] == "pending"
    again = client.post("watches", json={"term": "gaussian splatting"}).json()
    assert again["id"] == first.json()["id"]
    assert client.post("watches", json={"term": '  " '}).status_code == 422
    assert len(client.get("watches").json()) == 1
    assert client.post(f"watches/{again['id']}/retry").json()["runs"] == 0
    assert client.delete(f"watches/{again['id']}").status_code == 204
    assert client.get("watches").json() == []
    assert client.delete(f"watches/{again['id']}").status_code == 404


def test_found_term_is_stored_and_searchable(database, monkeypatch):
    monkeypatch.setattr(lookup, "search", lambda term: ([found("splatkit")], []))
    item = watch.add(database, "splatkit")
    result = watch.run(database, now())
    assert result == {"searched": 1, "found": ["splatkit"]}
    row = watch.listing(database)[0]
    assert (row["id"], row["status"], row["runs"], row["found"]) == (item["id"], "found", 1, 1)
    source = database.execute("SELECT source FROM events").fetchone()[0]
    assert source == watch.SOURCE


def test_gives_up_after_three_empty_rounds(database, monkeypatch):
    monkeypatch.setattr(lookup, "search", lambda term: ([], []))
    watch.add(database, "nothing-here")
    for _ in range(watch.MAX_RUNS):
        assert watch.listing(database)[0]["status"] == "pending"
        watch.run(database, now())
    row = watch.listing(database)[0]
    assert (row["status"], row["runs"]) == ("given_up", watch.MAX_RUNS)
    watch.run(database, now())
    assert watch.listing(database)[0]["runs"] == watch.MAX_RUNS
    # Queuing a given-up term again starts over.
    assert watch.add(database, "nothing-here")["status"] == "pending"


def test_offline_round_does_not_count(database, monkeypatch):
    monkeypatch.setattr(lookup, "search", lambda term: ([], list(lookup.SEARCHES)))
    watch.add(database, "offline")
    watch.run(database, now())
    row = watch.listing(database)[0]
    assert (row["status"], row["runs"]) == ("pending", 0)
    assert "GitHub" in row["error"]


def test_local_match_skips_network(database, monkeypatch):
    volleyball = found("volleyball").model_copy(update={"published": END - DAY})
    library.ingest(database, "test", [volleyball])
    monkeypatch.setattr(lookup, "search", lambda term: pytest.fail("unexpected search"))
    watch.add(database, "volleyball")
    watch.run(database, now())
    assert watch.listing(database)[0]["status"] == "found"


def test_given_up_terms_expire_but_found_terms_wait_for_the_digest(database, monkeypatch):
    monkeypatch.setattr(lookup, "search", lambda term: ([], []))
    watch.add(database, "old")
    database.execute("UPDATE watches SET runs=?", (watch.MAX_RUNS - 1,))
    found_id = watch.add(database, "kept")["id"]
    database.execute(
        "UPDATE watches SET status='found',found=1,last_run=? WHERE id=?",
        (iso(now() - watch.KEEP * 3), found_id),
    )
    watch.run(database, now() - watch.KEEP * 2)
    assert {w["term"]: w["status"] for w in watch.listing(database)}["old"] == "given_up"
    watch.run(database, now())
    assert [w["term"] for w in watch.listing(database)] == ["kept"]


def test_only_full_syncs_run_follow_ups(database, monkeypatch):
    calls = []
    monkeypatch.setattr(watch, "run", lambda db, stamp: calls.append(stamp))
    source = database.execute("SELECT id FROM configs WHERE section='sources'").fetchone()[0]
    jobs.sync(database, source)
    assert calls == []
    jobs.sync(database)
    assert len(calls) == 1


def test_lookup_sends_only_the_term_and_isolates_failures(monkeypatch):

    seen = {}
    repo = {
        "id": 9,
        "full_name": "demo/splat",
        "private": False,
        "fork": False,
        "created_at": "2024-05-01T00:00:00Z",
        "stargazers_count": 3,
        "license": None,
        "language": "Python",
        "description": "splat",
    }

    def fake_github(url):
        seen["github"] = parse_qs(urlsplit(url).query)
        return {"items": [repo, {**repo, "id": 10, "fork": True}]}

    def fake_hn(url, **kwargs):
        seen["hn"] = parse_qs(urlsplit(url).query)
        hit = {
            "objectID": "42",
            "title": "Ask HN: splat?",
            "url": None,
            "created_at": "2025-01-01T00:00:00Z",
        }
        return json.dumps({"hits": [hit]}).encode()

    def broken_arxiv(url):
        raise OSError("offline")

    monkeypatch.setattr(github, "_api", fake_github)
    monkeypatch.setattr(lookup, "fetch", fake_hn)
    monkeypatch.setattr(lookup.arxiv, "_page", broken_arxiv)
    candidates, failed = lookup.search('splat "kit"')
    assert failed == ["arXiv"]
    assert seen["github"]["q"] == ['"splat kit" archived:false is:public']
    assert seen["hn"]["query"] == ["splat kit"]
    assert [c.url for c in candidates] == [
        "https://github.com/demo/splat",
        "https://news.ycombinator.com/item?id=42",
    ]
    assert lookup.search("  ") == ([], [])


def test_digest_answers_each_queued_term(database):
    start = END - WEEK
    library.ingest(database, "test", [found("splatkit")])
    states = {
        "splatkit": ("found", 1, 1, END - DAY, start - DAY),
        "nowhere": ("given_up", 3, 0, END - DAY, start - DAY),
        "waiting": ("pending", 1, 0, END - DAY, start - DAY),
        "expired": ("given_up", 3, 0, start - DAY, start - 2 * DAY),
        "later": ("pending", 0, 0, None, END + DAY),
    }
    for term, (status, runs, hits, last, created) in states.items():
        watch.add(database, term)
        database.execute(
            "UPDATE watches SET status=?,runs=?,found=?,last_run=?,created=? WHERE term=?",
            (status, runs, hits, last and iso(last), iso(created), term),
        )
    digest = reports.publish(database, END)
    answers = digest["answers"]
    assert [a["term"] for a in answers] == ["splatkit", "nowhere", "waiting"]
    assert answers[0]["items"] == [
        {"title": "splatkit toolkit", "url": "https://example.org/splatkit"}
    ]
    assert answers[1]["items"] == [] and answers[2]["items"] == []
    markdown = digest["markdown"]
    assert "## 你搜尋過的關鍵字" in markdown
    assert (
        "- **splatkit**：找到 1 筆，例如 [splatkit toolkit](<https://example.org/splatkit>)"
        in markdown
    )
    assert "- **nowhere**：補搜 3 輪仍未找到，已停止" in markdown
    assert "- **waiting**：還沒找到，已補搜 1 次，下一輪繼續" in markdown
    # Found terms are done once reported. The others stay on the list.
    assert {w["term"] for w in watch.listing(database)} == {
        "nowhere",
        "waiting",
        "expired",
        "later",
    }
    again = reports.publish(database, END, regenerate=True)
    assert [a["term"] for a in again["answers"]] == ["splatkit", "nowhere", "waiting"]
    # The issue keeps the answers it gave, whatever happens to the list later.
    database.execute("DELETE FROM watches")
    stored = reports.fetch(database, digest["id"])
    assert stored["answers"] == answers
    messages = [body for _, body in reports.posts(stored, db.settings(database))]
    assert any(m.startswith("## 你搜尋過的關鍵字\n- **splatkit**") for m in messages)
    reports.delete(database, digest["id"])
    left = database.execute("SELECT digest_id FROM digest_answers").fetchall()
    assert [r[0] for r in left] == [again["id"]]


def test_digest_without_queued_terms_has_no_answers(database):
    digest = reports.generate(database, END - WEEK, END)
    assert digest["answers"] == []
    assert "你搜尋過的關鍵字" not in digest["markdown"]


def test_dismissed_term_stays_for_the_digest(client, database):
    library.ingest(database, "test", [found("splatkit")])
    item = watch.add(database, "splatkit")
    database.execute(
        "UPDATE watches SET status='found',found=1,runs=1,last_run=?,created=? WHERE id=?",
        (iso(END - DAY), iso(END - WEEK - DAY), item["id"]),
    )
    assert client.post(f"watches/{item['id']}/dismiss").status_code == 204
    assert client.post("watches/999/dismiss").status_code == 404
    (row,) = client.get("watches").json()
    assert row["dismissed"] is True
    assert [a["term"] for a in reports.generate(database, END - WEEK, END)["answers"]] == [
        "splatkit"
    ]
    watch.remove(database, item["id"])
    assert db.get(database, watch.DISMISSED) == []


def test_star_threshold_keeps_the_best_when_none_qualifies():
    def project(name, stars):
        return Candidate(
            key="github:" + name,
            kind="repo",
            title=name,
            url="https://github.com/demo/" + name,
            published=END,
            meta={"stars": stars},
        )

    few = [project(str(n), n) for n in range(5)]
    story = found("story")
    kept = lookup.notable([*few, story], 20)
    assert [c.key for c in kept] == ["github:2", "github:3", "github:4", story.key]
    kept = lookup.notable([*few, project("big", 20), story], 20)
    assert [c.key for c in kept] == ["github:big", story.key]
