"""Event ledger, incremental indexing, search and personal feedback."""

import json
from collections import Counter
from datetime import datetime, timedelta

from . import db as store
from .chinese import CJK, basic
from .ranking import match, score
from .schema import Feedback, iso, now, public_link


def valid(url):
    try:
        public_link(url)
        return True
    except ValueError:
        return False


def reindex(db, event_id):
    row = db.execute("SELECT body,analysis FROM events WHERE id=?", (event_id,)).fetchone()
    data = json.loads(row[0])
    meta = data["meta"]
    text = "\n".join(
        [
            data["title"],
            data["excerpt"],
            *data["tags"],
            data["url"],
            str(meta.get("authors", "")),
            str(meta.get("language", "")),
            row[1] or "",
        ]
    ).casefold()
    db.execute("INSERT OR REPLACE INTO search(rowid,content) VALUES(?,?)", (event_id, text))


def ingest(db, source, candidates):
    added = 0
    collected = iso()
    topics = store.configs(db, "topics")
    by_name = {t.name: t.id for t in topics}
    for c in candidates:
        if not valid(c.url) or not c.title.strip():
            continue
        body = c.model_dump(mode="json")
        body["links"] = list(dict.fromkeys(link for link in c.links if valid(link)))[:50]
        published = iso(c.published) if c.published else None
        body["published"] = published
        db.execute("INSERT OR IGNORE INTO items(key) VALUES(?)", (c.key,))
        item_id = db.execute("SELECT id FROM items WHERE key=?", (c.key,)).fetchone()[0]
        key = (item_id, c.event_type, c.version)
        old = db.execute(
            "SELECT id,body,kind,published FROM events WHERE item_id=? AND event_type=? AND version=?",
            key,
        ).fetchone()
        if old:
            previous = json.loads(old["body"])
            if c.kind == "discovery" and old["kind"] != "discovery":
                continue
            if not published and old["published"]:
                continue
            body["links"] = list(dict.fromkeys(body["links"] + previous["links"]))[:50]
            if previous["meta"].get("discovery"):
                body["meta"]["discovery"] = True
            if previous == body:
                continue
            if (
                old["kind"] != "discovery"
                and c.kind == old["kind"]
                and len(body["excerpt"]) < len(previous["excerpt"])
            ):
                body["excerpt"] = previous["excerpt"]
            event_id = old["id"]
            reset = any(body[k] != previous[k] for k in ("title", "excerpt", "url"))
            db.execute(
                "UPDATE events SET body=?,published=?,kind=?,analysis=CASE WHEN ? THEN NULL ELSE analysis END WHERE id=?",
                (store.dumps(body), published, c.kind, reset, event_id),
            )
            db.execute("DELETE FROM event_topics WHERE event_id=?", (event_id,))
        else:
            event_id = db.execute(
                "INSERT INTO events(item_id,event_type,version,source,kind,published,collected,body) VALUES(?,?,?,?,?,?,?,?)",
                (*key, source, c.kind, published, collected, store.dumps(body)),
            ).lastrowid
            added += 1
        db.executemany(
            "INSERT INTO event_topics VALUES(?,?)",
            ((by_name[t[0]], event_id) for t in match(body, topics)[0]),
        )
        reindex(db, event_id)
    return added


def feedback(db, item_id, patch):
    with store.transaction(db):
        row = db.execute("SELECT feedback FROM items WHERE id=?", (item_id,)).fetchone()
        if not row:
            raise LookupError("找不到項目")
        old = Feedback(**json.loads(row[0]))
        updated = Feedback(**(old.model_dump() | patch))
        db.execute("UPDATE items SET feedback=? WHERE id=?", (updated.model_dump_json(), item_id))
        if old.rating != updated.rating:
            stamp = iso()
            db.execute("UPDATE items SET rated_at=? WHERE id=?", (stamp, item_id))
            db.execute(
                "INSERT INTO ratings(item_id,created,rating) VALUES(?,?,?)",
                (item_id, stamp, updated.rating),
            )
    return updated


def learning(db, topics):
    """Bounded adjustment; wait for four weeks of observations to avoid a cold-start bias."""
    first = db.execute("SELECT min(created) FROM ratings").fetchone()[0]
    if not first or datetime.fromisoformat(first) > now() - timedelta(weeks=4):
        return {}
    votes = Counter()
    totals = Counter()
    for row in db.execute(
        """SELECT json_extract(i.feedback,'$.rating'),e.body FROM items i JOIN events e
        ON e.id=(SELECT id FROM events WHERE item_id=i.id ORDER BY published DESC LIMIT 1)
        WHERE rated_at>=?""",
        (iso(now() - timedelta(weeks=12)),),
    ):
        if not row[0]:
            continue
        for name, *_ in match(json.loads(row[1]), topics)[0]:
            votes[name] += 1 if row[0] in ("useful", "missed") else -1
            totals[name] += 1
    return {k: round(v / (4 + totals[k]), 2) for k, v in votes.items()}


def unpack(row, topics, cfg, adjust):
    info = json.loads(row["body"])
    info.update(
        id=row["item_id"],
        event_id=row["id"],
        source=row["source"],
        feedback=Feedback(**json.loads(row["feedback"])).model_dump(),
    )
    score(info, topics, cfg, adjust)
    analysis = json.loads(row["analysis"]) if row["analysis"] else {}
    if CJK.search(analysis.get("summary", "")):
        info.update(analysis)
    else:
        info.update(basic(info))
    return info


def clean(item):
    return {k: v for k, v in item.items() if not k.startswith("_")}


BASE = "SELECT e.*,i.feedback FROM events e JOIN items i ON i.id=e.item_id"


def query(
    db,
    *,
    q="",
    kind=None,
    topic="",
    start=None,
    end=None,
    saved=None,
    later=None,
    read=None,
    page=1,
    size=20,
    item_id=None,
):
    cfg = store.settings(db)
    topics = store.configs(db, "topics")
    adjust = learning(db, topics)
    clauses = ["1=1"]
    args = []
    for field, value in [("e.kind", kind), ("e.item_id", item_id)]:
        if value is not None:
            clauses.append(field + "=?")
            args.append(value)
    for key, value in [("saved", saved), ("later", later), ("read", read)]:
        if value is not None:
            clauses.append(f"coalesce(json_extract(i.feedback,'$.{key}'),0)=?")
            args.append(value)
    if start:
        clauses.append("e.published>=?")
        args.append(iso(start))
    if end:
        clauses.append("e.published<?")
        args.append(iso(end))
    for word in q.casefold().split()[:12]:
        if len(word) >= 3:
            clauses.append("e.id IN (SELECT rowid FROM search WHERE search MATCH ?)")
            args.append('"' + word.replace('"', '""') + '"')
        else:
            clauses.append("e.id IN (SELECT rowid FROM search WHERE instr(content,?)>0)")
            args.append(word)
    if topic:
        clauses.append("""e.id IN (SELECT event_id FROM event_topics WHERE topic_id=
                       (SELECT id FROM configs WHERE section='topics' AND name=?))""")
        args.append(topic)
    sql = (
        """SELECT e.id,e.item_id,e.published FROM events e JOIN items i ON i.id=e.item_id WHERE """
        + " AND ".join(clauses)
    )
    offset = (page - 1) * size
    total = db.execute("SELECT count(DISTINCT item_id) FROM (" + sql + ")", args).fetchone()[0]
    sql = (
        BASE
        + """ WHERE e.id IN (SELECT id FROM (SELECT *,row_number() OVER (PARTITION BY item_id ORDER BY published DESC,id DESC) rn
               FROM ("""
        + sql
        + """)) WHERE rn=1 ORDER BY published DESC,id DESC LIMIT ? OFFSET ?)
              ORDER BY e.published DESC,e.id DESC"""
    )
    found = [clean(unpack(r, topics, cfg, adjust)) for r in db.execute(sql, [*args, size, offset])]
    return {
        "items": found,
        "total": total,
        "page": page,
        "size": size,
        "scope": "僅搜尋已蒐集的資料",
    }


def pool(db, cfg, start, end, topic, official):
    topics = store.configs(db, "topics")
    adjust = learning(db, topics)
    sql = BASE + " WHERE e.published<? AND e.published>=?"
    args = [iso(end), iso(start)]
    if official:
        sql = (
            BASE
            + """ WHERE e.published<? AND (e.published>=? OR
                (e.collected>=? AND e.published>=? AND e.collected<?))
                AND NOT EXISTS(SELECT 1 FROM included x JOIN digests d ON d.id=x.digest_id
                WHERE x.event_id=e.id AND d.end<?)"""
        )
        args.extend([iso(start), iso(start - timedelta(days=14)), iso(end), iso(end)])
    for row in db.execute(sql, args):
        obj = unpack(row, topics, cfg, adjust)
        if topic and topic not in obj["topics"]:
            continue
        if row["published"] < iso(start):
            obj["reason"] = "前期補收 · " + obj["reason"]
        yield obj
