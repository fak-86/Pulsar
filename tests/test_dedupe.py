"""One repository per project: copies and ports by other owners are dropped."""

from datetime import datetime

import pytest

from pids import credentials, dedupe, library, reports, sources
from pids import db as store
from pids.schema import DAY, TZ, Candidate

END = datetime(2026, 12, 20, 20, tzinfo=TZ)


@pytest.fixture
def database(monkeypatch, tmp_path):
    monkeypatch.setenv("PULSAR_DATA", str(tmp_path))
    monkeypatch.setattr(credentials, "load", lambda: None)
    monkeypatch.setattr(sources, "collect", lambda *a: [])
    store.initialize()
    with store.connect() as conn:
        yield conn


def repo(full, stars, description="", created="2026-12-18T00:00:00+00:00"):
    return dedupe.parse(full, "https://github.com/" + full, description, stars, created)


def test_same_name_copies_keep_the_original():
    repos = [
        repo("open-jarvis/OpenJarvis", 5200, created="2026-01-01T00:00:00+00:00"),
        repo("someone/OpenJarvis", 3),
        repo("other/openjarvis-android", 40),
        repo("fan/my-assistant", 10, "Personal assistant based on open-jarvis/OpenJarvis"),
        # Inspired-by projects and an owner's own repositories are separate projects.
        repo("codeWithNitish01/OpenSample", 900, "Voice assistant inspired by JARVIS"),
        repo("open-jarvis/OpenJarvis-docs", 12),
    ]
    assert dedupe.redundant(repos, 1000) == {
        "someone/OpenJarvis",
        "other/openjarvis-android",
        "fan/my-assistant",
    }


def test_copies_keep_one_and_notable_derivatives():
    repos = [
        repo("codeWithNitish01/OpenSample", 900),
        repo("TerraRoot3/OpenSample", 120),
        repo("TerraRoot3/opensample-apps", 1),
        repo("castle923/OpenSample-KR", 30),
    ]
    assert dedupe.redundant(repos, 1000) == {
        "TerraRoot3/OpenSample",
        "TerraRoot3/opensample-apps",
        "castle923/OpenSample-KR",
    }
    big = [repo("a/Agent-Lab", 20000), repo("b/agent-lab-pro", 12000), repo("c/AgentLab", 999)]
    # A derivative with its own following (≥ the setting and half the leader) stays.
    assert dedupe.redundant(big, 1000) == {"c/AgentLab"}
    assert dedupe.redundant(big, 15000) == {"b/agent-lab-pro", "c/AgentLab"}


def test_short_or_unrelated_names_stay_apart():
    repos = [repo("a/agent", 50), repo("b/agents-kit", 5), repo("c/transformers", 9)]
    assert dedupe.redundant(repos, 1000) == set()
    assert not dedupe.related(repo("a/opensky", 9), repo("b/open-skydive", 1))
    assert not dedupe.related(repo("a/.github", 9), repo("b/.github", 1))
    assert dedupe.related(repo("a/OpenSample", 9), repo("b/opensamplev2", 1))
    assert dedupe.parse("x", "https://example.org/a/b") is None


def candidate(full, stars, description=""):
    return Candidate(
        key="github:" + full,
        kind="repo",
        title=full,
        url="https://github.com/" + full,
        published=END - DAY,
        event_type="created",
        excerpt=description or "AI agent framework with MCP tool calling",
        meta={"stars": stars, "repo_url": "https://github.com/" + full},
    )


def test_collection_skips_copies_of_known_projects(database):
    with store.transaction(database):
        library.ingest(database, "demo", [candidate("open-jarvis/OpenJarvis", 5000)])
    copies = [candidate("x/OpenJarvis", 2), candidate("y/openjarvis-cli", 5)]
    with store.transaction(database):
        assert library.ingest(database, "demo", [*copies, candidate("z/Other-Agent", 1)]) == 1
    keys = {r[0] for r in database.execute("SELECT key FROM items")}
    assert keys == {"github:open-jarvis/OpenJarvis", "github:z/Other-Agent"}


def test_digest_keeps_original_among_stored_copies(database):
    # Copies stored before the rule existed are still left out of the digest.
    store.put(database, "settings", {"fork_min_stars": 0})
    with store.transaction(database):
        library.ingest(
            database, "demo", [candidate("a/OpenSample", 900), candidate("b/OpenSample", 500)]
        )
    store.put(database, "settings", {})
    titles = [i["title"] for i in reports.generate(database, END - 7 * DAY, END)["items"]]
    assert titles == ["a/OpenSample"]


def test_digest_is_grouped_into_topic_blocks(database):
    def paper(key, title):
        return Candidate(
            key=key,
            kind="paper",
            title=title,
            url="https://arxiv.org/abs/" + key,
            published=END - DAY,
            excerpt="We propose a method. Experiments show gains on a benchmark dataset.",
        )

    with store.transaction(database):
        library.ingest(
            database,
            "demo",
            [
                paper("2612.00001", "Multi-agent tool calling"),
                paper("2612.00002", "Volleyball object tracking"),
                paper("2612.00003", "AI agent memory"),
            ],
        )
    plain = reports.generate(database, END - 7 * DAY, END)
    assert [s["topic"] for s in plain["sections"]] == ["AI Agent", "電腦視覺"]
    md = plain["markdown"]
    assert md.index("## 一分鐘看完") < md.index("## AI Agent") < md.index("## 電腦視覺")
    assert plain["count"] == 3 and md.count("**本週大事**") == 2
    assert plain["sections"][0]["events"][0] == "本週共蒐集 論文 2 則。"
    opening, week, *items = reports.posts(plain, store.settings(database))
    assert opening[0] is None and "一分鐘看完" in opening[1] and "表符" in opening[1]
    assert week[0] is None and "AI Agent · 本週大事" in week[1]
    assert {item_id for item_id, _ in items if item_id} == {i["id"] for i in plain["items"]}
    assert items[0][1].startswith("**AI Agent** · 論文 · demo")
