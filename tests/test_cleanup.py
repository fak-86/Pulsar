"""What the periodic cleanup removes, and what it must never touch."""

from datetime import timedelta

from test_core import END, client, database, event, insert  # noqa: F401 - shared fixtures

from pids import cleanup, db, jobs, library, reports, watch
from pids.schema import DAY, WEEK, iso

LATER = END + 6 * WEEK


def keys(conn):
    return {r[0] for r in conn.execute("SELECT key FROM items")}


def collected(conn, stamp):
    conn.execute("UPDATE events SET collected=?", (iso(stamp),))


def test_keeps_what_matters_and_the_best_matches(database):  # noqa: F811
    db.put(database, "settings", {"cleanup_keep": 1})
    off_topic = {"title": "Other", "excerpt": "Nothing"}
    insert(
        database,
        event("weak", title="Paper", excerpt="occlusion"),
        event("strong", excerpt="volleyball benchmark dataset"),
        *[event(k, **off_topic) for k in ("saved", "later", "noted", "rated", "cleared", "plain")],
    )
    ids = {r["key"]: r["id"] for r in database.execute("SELECT id,key FROM items")}
    library.feedback(database, ids["saved"], {"saved": True})
    library.feedback(database, ids["later"], {"later": True})
    library.feedback(database, ids["noted"], {"note": "想法"})
    library.feedback(database, ids["rated"], {"rating": "irrelevant"})
    library.feedback(database, ids["cleared"], {"saved": True})
    library.feedback(database, ids["cleared"], {"saved": False})
    library.feedback(database, ids["plain"], {"read": True})
    collected(database, END - DAY)
    result = cleanup.run(database, LATER)
    assert result["removed"] == 2 and result["backup"]
    assert keys(database) == {"strong", "saved", "later", "noted", "rated", "cleared"}
    assert library.query(database, q="occlusion")["total"] == 0
    assert database.execute("SELECT count(*) FROM search").fetchone()[0] == 6
    # Stable: the same week is not cut again, and only the first cleanup makes a backup.
    assert cleanup.run(database, LATER) == {"removed": 0, "backup": ""}


def test_digest_items_recent_items_and_searches_stay(database):  # noqa: F811
    db.put(database, "settings", {"cleanup_keep": 0})
    insert(database, event("reported"))
    issue = reports.publish(database, END)
    insert(database, event("unreported", title="Other", excerpt="Nothing"))
    with db.transaction(database):
        library.ingest(database, watch.SOURCE, [event("asked", title="Other", excerpt="Wanted")])
    collected(database, END - DAY)
    assert cleanup.run(database, END + DAY)["removed"] == 0
    assert cleanup.run(database, END + 2 * WEEK)["removed"] == 1
    assert keys(database) == {"reported", "asked"}
    assert cleanup.run(database, LATER)["removed"] == 1
    assert reports.fetch(database, issue["id"])["items"][0]["key"] == "reported"


def test_never_removes_what_the_next_digest_has_not_seen(database):  # noqa: F811
    db.put(database, "settings", {"cleanup_keep": 0})
    reports.publish(database, END)
    insert(database, event("pending", published=END + DAY))
    collected(database, END + DAY)
    assert cleanup.plan(database, LATER) == []


def test_scheduler_cleans_once_a_day_and_can_be_switched_off(database, monkeypatch):  # noqa: F811
    runs = []
    original = cleanup.run
    monkeypatch.setattr(cleanup, "run", lambda *a: runs.append(a) or original(*a))
    for hours in (0, 1, 25):
        jobs.tick(database, END + timedelta(hours=hours))
    assert len(runs) == 2
    db.put(database, "settings", {"cleanup_enabled": False})
    jobs.tick(database, END + timedelta(hours=60))
    assert len(runs) == 2


def test_cleanup_api(client, database):  # noqa: F811
    insert(database, event("old", title="Other", excerpt="Nothing"))
    collected(database, END - 52 * WEEK)
    assert client.get("cleanup").json()["removable"] == 1
    assert client.post("cleanup").json()["removed"] == 1
    assert client.get("cleanup").json()["last"]
    assert client.get("inbox").json() == {"checked": None, "error": ""}
