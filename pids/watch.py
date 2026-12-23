"""Follow-up searches for library queries that found nothing.

A term is queued only when the user asks for it. Each sync of all sources searches up to
MAX_TERMS pending terms on GitHub, arXiv and Hacker News, stores what comes back like any
other collected item, then checks the library again. A term is marked found once the
library has a match, and given up after MAX_RUNS rounds without one. A found term waits
for the next official digest to report it, then leaves the list. A given-up term stays for
a retry and is removed KEEP after its last round.
"""

import logging
from datetime import timedelta

from . import db as store
from . import library
from .schema import iso, now
from .sources import lookup

log = logging.getLogger(__name__)

MAX_TERMS = 5
MAX_RUNS = 3
KEEP = timedelta(days=30)
SOURCE = "補搜"
DISMISSED = "watch_dismissed"


def normalize(term: str) -> str:
    term = " ".join(term.split())
    if not lookup.clean(term):
        raise ValueError("請輸入要補搜的關鍵字")
    return term


def listing(db) -> list[dict]:
    rows = db.execute(
        "SELECT * FROM watches ORDER BY status='pending' DESC, coalesce(last_run,created) DESC, id DESC"
    )
    hidden = set(store.get(db, DISMISSED, []))
    return [dict(r) | {"dismissed": r["id"] in hidden} for r in rows]


def dismiss(db, watch_id: int) -> None:
    """Hide a found term from the home page. The digest still answers it."""
    _get(db, watch_id)
    hidden = store.get(db, DISMISSED, [])
    if watch_id not in hidden:
        store.put(db, DISMISSED, [*hidden, watch_id])


def _forget(db, watch_ids) -> None:
    hidden = store.get(db, DISMISSED, [])
    if any(i in hidden for i in watch_ids):
        store.put(db, DISMISSED, [i for i in hidden if i not in set(watch_ids)])


def _get(db, watch_id: int) -> dict:
    row = db.execute("SELECT * FROM watches WHERE id=?", (watch_id,)).fetchone()
    if not row:
        raise LookupError("找不到補搜項目")
    return dict(row)


def add(db, term: str) -> dict:
    term = normalize(term)
    row = db.execute("SELECT id,status FROM watches WHERE term=?", (term,)).fetchone()
    if row is None:
        watch_id = db.execute(
            "INSERT INTO watches(term,created) VALUES(?,?)", (term, iso())
        ).lastrowid
    else:
        watch_id = row["id"]
        if row["status"] == "given_up":
            retry(db, watch_id)
    return _get(db, watch_id)


def retry(db, watch_id: int) -> dict:
    _get(db, watch_id)
    _forget(db, [watch_id])
    db.execute(
        "UPDATE watches SET status='pending',runs=0,found=0,error='' WHERE id=?", (watch_id,)
    )
    return _get(db, watch_id)


def remove(db, watch_id: int) -> None:
    if not db.execute("DELETE FROM watches WHERE id=?", (watch_id,)).rowcount:
        raise LookupError("找不到補搜項目")
    _forget(db, [watch_id])


def _hits(db, term: str) -> int:
    return library.query(db, q=term, size=1)["total"]


ANSWER_ITEMS = 3


def answers(db, start, end) -> list[dict]:
    """What the digest for [start, end) tells the user about the terms they queued.

    Terms still being searched appear in every digest. A found term appears until an
    official digest reports it, see reported(). A given-up term appears once, in the
    digest whose period holds its last round.
    """
    rows = db.execute(
        """SELECT * FROM watches WHERE created<? AND
           (status IN ('pending','found') OR (last_run>=? AND last_run<?))
           ORDER BY status='pending', status='given_up', id""",
        (iso(end), iso(start), iso(end)),
    ).fetchall()
    result = []
    for row in rows:
        items = []
        if row["status"] == "found":
            found = library.query(db, q=row["term"], size=ANSWER_ITEMS)["items"]
            items = [
                {"title": it.get("display_title") or it["title"], "url": it["url"]} for it in found
            ]
        result.append(
            {
                "term": row["term"],
                "status": row["status"],
                "found": row["found"],
                "runs": row["runs"],
                "items": items,
            }
        )
    return result


def reported(db, entries) -> None:
    """An official digest answered these terms: found ones are done and leave the list."""
    terms = [e["term"] for e in entries if e["status"] == "found"]
    done = [
        r[0]
        for term in terms
        for r in db.execute(
            "DELETE FROM watches WHERE term=? AND status='found' RETURNING id", (term,)
        ).fetchall()
    ]
    _forget(db, done)


def answer(entry: dict) -> str:
    """One plain sentence for one queued term, without the matching items."""
    if entry["status"] == "found":
        return f"找到 {entry['found']} 筆"
    if entry["status"] == "given_up":
        return f"補搜 {entry['runs']} 輪仍未找到，已停止。可在補搜清單重試或換個關鍵字"
    if entry["runs"]:
        return f"還沒找到，已補搜 {entry['runs']} 次，下一輪繼續"
    return "還沒找到，下一輪同步時開始補搜"


def run(db, stamp=None) -> dict:
    """Search pending terms. Callers hold db.exclusive, as for a sync."""
    stamp = stamp or now()
    expired = db.execute(
        "DELETE FROM watches WHERE status='given_up' AND last_run<? RETURNING id",
        (iso(stamp - KEEP),),
    ).fetchall()
    _forget(db, [r[0] for r in expired])
    rows = db.execute(
        "SELECT id,term,runs FROM watches WHERE status='pending' ORDER BY coalesce(last_run,''),id LIMIT ?",
        (MAX_TERMS,),
    ).fetchall()
    found_terms = []
    for row in rows:
        runs, error = row["runs"], ""
        hits = _hits(db, row["term"])
        if not hits:
            candidates, failed = lookup.search(row["term"])
            candidates = lookup.notable(candidates, store.settings(db).repo_min_stars)
            with store.transaction(db):
                library.ingest(db, SOURCE, candidates)
            hits = _hits(db, row["term"])
            if failed:
                error = "無法連線：" + "、".join(failed)
            if len(failed) < len(lookup.SEARCHES):
                runs += 1
        status = "found" if hits else ("given_up" if runs >= MAX_RUNS else "pending")
        if hits:
            found_terms.append(row["term"])
        db.execute(
            "UPDATE watches SET status=?,runs=?,found=?,last_run=?,error=? WHERE id=?",
            (status, runs, hits, iso(stamp), error, row["id"]),
        )
        log.info("補搜 %s: %d 筆", row["term"], hits)
    return {"searched": len(rows), "found": found_terms}
