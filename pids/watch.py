"""Follow-up searches for library queries that found nothing.

A term is queued only when the user asks for it. Each sync of all sources searches up to
MAX_TERMS pending terms on GitHub, arXiv and Hacker News, stores what comes back like any
other collected item, then checks the library again. A term is marked found once the
library has a match, and given up after MAX_RUNS rounds without one. Finished terms are
removed KEEP after their last round.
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


def normalize(term: str) -> str:
    term = " ".join(term.split())
    if not lookup.clean(term):
        raise ValueError("請輸入要補搜的關鍵字")
    return term


def listing(db) -> list[dict]:
    rows = db.execute(
        "SELECT * FROM watches ORDER BY status='pending' DESC, coalesce(last_run,created) DESC, id DESC"
    )
    return [dict(r) for r in rows]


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
    db.execute(
        "UPDATE watches SET status='pending',runs=0,found=0,error='' WHERE id=?", (watch_id,)
    )
    return _get(db, watch_id)


def remove(db, watch_id: int) -> None:
    if not db.execute("DELETE FROM watches WHERE id=?", (watch_id,)).rowcount:
        raise LookupError("找不到補搜項目")


def _hits(db, term: str) -> int:
    return library.query(db, q=term, size=1)["total"]


def run(db, stamp=None) -> dict:
    """Search pending terms. Callers hold db.exclusive, as for a sync."""
    stamp = stamp or now()
    db.execute("DELETE FROM watches WHERE status<>'pending' AND last_run<?", (iso(stamp - KEEP),))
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
