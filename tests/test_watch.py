"""Follow-up searches for empty library queries. No public network required."""

import json
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from pids import api, credentials, db, jobs, library, notify, sources, watch
from pids.schema import DAY, TZ, Candidate, now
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


def test_finished_terms_expire(database, monkeypatch):
    monkeypatch.setattr(lookup, "search", lambda term: ([found("old")], []))
    watch.add(database, "old")
    watch.run(database, now() - watch.KEEP * 2)
    watch.run(database, now())
    assert watch.listing(database) == []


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
