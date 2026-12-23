"""Remove old, unused items so the library stays readable.

Always kept: anything saved, queued for reading, rated or annotated, everything that
appeared in a digest, and recent results of a follow-up search. Of the rest, each week
of collected items keeps its best `cleanup_keep` matches for the followed topics.
"""

import logging
import sqlite3
from datetime import datetime, timedelta

from . import db as store
from . import library, watch
from .schema import DAY, TZ, iso, now

log = logging.getLogger(__name__)
STATE = "last_cleanup"

_CANDIDATES = """SELECT e.*,i.feedback FROM events e JOIN items i ON i.id=e.item_id
    WHERE e.id=(SELECT id FROM events WHERE item_id=i.id ORDER BY published DESC,id DESC LIMIT 1)
    AND NOT EXISTS(SELECT 1 FROM events x WHERE x.item_id=i.id AND x.collected>=:limit)
    AND NOT EXISTS(SELECT 1 FROM events x JOIN included n ON n.event_id=x.id WHERE x.item_id=i.id)
    AND NOT EXISTS(SELECT 1 FROM events x WHERE x.item_id=i.id AND x.source=:watch
                   AND x.collected>=:searched)
    AND NOT EXISTS(SELECT 1 FROM ratings r WHERE r.item_id=i.id)
    AND NOT coalesce(json_extract(i.feedback,'$.saved'),0)
    AND NOT coalesce(json_extract(i.feedback,'$.later'),0)
    AND coalesce(json_extract(i.feedback,'$.rating'),'')=''
    AND coalesce(json_extract(i.feedback,'$.note'),'')=''"""


def plan(db, stamp=None) -> list[int]:
    """Item ids that the next cleanup removes."""
    stamp = stamp or now()
    cfg = store.settings(db)
    limit = iso(stamp - timedelta(days=cfg.cleanup_days))
    # Never remove what the next digest has not considered yet.
    if last := db.execute("SELECT max(end) FROM digests").fetchone()[0]:
        limit = min(limit, last)
    topics = store.configs(db, "topics")
    adjust = library.learning(db, topics)
    weeks: dict[tuple, list] = {}
    removed = []
    args = {"limit": limit, "watch": watch.SOURCE, "searched": iso(stamp - watch.KEEP)}
    for row in db.execute(_CANDIDATES, args):
        item = library.unpack(row, topics, cfg, adjust)
        if item["topics"] and item["score"] >= cfg.min_score:
            week = datetime.fromisoformat(row["collected"]).astimezone(TZ).isocalendar()[:2]
            weeks.setdefault(week, []).append(
                (item["score"], item["_preferred"], row["published"] or "", row["item_id"])
            )
        else:
            removed.append(row["item_id"])
    for ranked in weeks.values():
        ranked.sort(reverse=True)
        removed.extend(entry[-1] for entry in ranked[cfg.cleanup_keep :])
    return removed


def run(db, stamp=None) -> dict:
    """Callers hold db.exclusive. The first cleanup makes a database backup beforehand."""
    stamp = stamp or now()
    ids = plan(db, stamp)
    backup = ""
    if ids and not store.get(db, "cleaned"):
        backup = store.backup(db)
    with store.transaction(db):
        keys = [(i,) for i in ids]
        db.executemany(
            "DELETE FROM search WHERE rowid IN (SELECT id FROM events WHERE item_id=?)", keys
        )
        db.executemany("DELETE FROM events WHERE item_id=?", keys)
        db.executemany("DELETE FROM items WHERE id=?", keys)
        db.execute("DELETE FROM ai_cache WHERE created_at<?", (iso(stamp - 90 * DAY),))
        store.put(db, STATE, iso(stamp))
        if ids:
            store.put(db, "cleaned", True)
    if ids:
        log.info("清理 %d 則舊情報", len(ids))
        _shrink(db)
    return {"removed": len(ids), "backup": backup}


def _shrink(db):
    free = db.execute("PRAGMA freelist_count").fetchone()[0]
    if free * 5 > db.execute("PRAGMA page_count").fetchone()[0]:
        try:
            db.execute("VACUUM")
        except sqlite3.OperationalError:
            log.info("資料庫使用中，下次清理再釋放磁碟空間")


def due(db, stamp) -> bool:
    last = store.get(db, STATE)
    return not last or datetime.fromisoformat(last) <= stamp - DAY
