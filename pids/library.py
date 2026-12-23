"""Event ledger, incremental indexing, search and personal feedback."""

import json
from collections import Counter
from datetime import timedelta

from . import db as store
from . import dedupe
from .chinese import CJK, basic
from .ranking import match, score, signs, title_words
from .schema import YEAR, Feedback, iso, now, public_link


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


def _copies(db, candidates):
    """Keys of new repository candidates that only copy a project already collected."""
    repos = {}
    for row in db.execute(
        """SELECT i.key,e.body FROM events e JOIN items i ON i.id=e.item_id
        WHERE e.kind='repo' AND e.event_type='created'"""
    ):
        body = json.loads(row["body"])
        meta = body.get("meta") or {}
        found = dedupe.parse(
            row["key"], body["url"], body["excerpt"], meta.get("stars"), body.get("published")
        )
        if found:
            repos[row["key"]] = found
    fresh = set()
    for c in candidates:
        if c.kind == "repo" and c.event_type == "created":
            published = iso(c.published) if c.published else ""
            found = dedupe.parse(c.key, c.url, c.excerpt, c.meta.get("stars"), published)
            if found:
                repos[c.key] = found
                fresh.add(c.key)
    if not fresh:
        return set()
    limit = store.settings(db).fork_min_stars
    return dedupe.redundant(list(repos.values()), limit) & fresh


def ingest(db, source, candidates):
    candidates = list(candidates)
    copies = _copies(db, candidates)
    added = 0
    collected = iso()
    topics = store.configs(db, "topics")
    by_name = {t.name: t.id for t in topics}
    for c in candidates:
        if c.key in copies or not valid(c.url) or not c.title.strip():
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
        # Saving an item is the main sign of interest, so it is recorded like a rating.
        changes = [updated.rating] if old.rating != updated.rating else []
        if old.saved != updated.saved:
            changes.append("saved" if updated.saved else "unsaved")
        if changes:
            stamp = iso()
            db.execute("UPDATE items SET rated_at=? WHERE id=?", (stamp, item_id))
            db.executemany(
                "INSERT INTO ratings(item_id,created,rating) VALUES(?,?,?)",
                [(item_id, stamp, change) for change in changes],
            )
    return updated


def interest(feedback):
    """+1 for a saved item, -1 for one marked not interesting, 0 when nothing was said."""
    if feedback.rating in ("irrelevant", "duplicate"):
        return -1
    return int(feedback.saved or feedback.rating in ("useful", "missed"))


def learning(db, topics):
    """Taste from the last twelve weeks: topics, kinds and recurring title words.

    Every value is votes / (4 + observations), so a few clicks only nudge the ranking and
    the effect grows as evidence builds up. All of it is computed and kept locally.
    """
    votes = Counter()
    totals = Counter()
    for row in db.execute(
        """SELECT i.feedback,e.body FROM items i JOIN events e
        ON e.id=(SELECT id FROM events WHERE item_id=i.id ORDER BY published DESC LIMIT 1)
        WHERE rated_at>=?""",
        (iso(now() - timedelta(weeks=12)),),
    ):
        vote = interest(Feedback.model_validate_json(row[0]))
        if not vote:
            continue
        body = json.loads(row[1])
        keys = [name for name, *_ in match(body, topics)[0]]
        keys += [("kind", body["kind"]), *(("word", w) for w in title_words(body["title"]))]
        for key in keys:
            votes[key] += vote
            totals[key] += 1
    return {
        key: round(v / (4 + totals[key]), 2)
        for key, v in votes.items()
        # One title is no pattern. A word counts once two items agree on it.
        if v and (not isinstance(key, tuple) or key[0] != "word" or abs(v) >= 2)
    }


def liked(db, topics):
    """Everything saved or rated worth reading as (item, phrases, words), most recent first."""
    result = []
    for row in db.execute(
        """SELECT i.id,i.feedback,e.body FROM items i JOIN events e
        ON e.id=(SELECT id FROM events WHERE item_id=i.id ORDER BY published DESC,id DESC LIMIT 1)
        WHERE i.rated_at IS NOT NULL ORDER BY i.rated_at DESC"""
    ):
        opinion = Feedback.model_validate_json(row["feedback"])
        if interest(opinion) > 0:
            body = json.loads(row["body"])
            entry = {"id": row["id"], "title": body["title"], "feedback": opinion.model_dump()}
            result.append((entry, *signs(body, topics)))
    return result


def recommended(db, items):
    """Give items that appeared in a digest the reason written for that digest."""
    wanted = {item["event_id"]: item for item in items}
    marks = ",".join("?" * len(wanted))
    issues = db.execute(
        f"""SELECT snapshot FROM digests WHERE id IN
        (SELECT digest_id FROM included WHERE event_id IN ({marks})) ORDER BY end,version""",
        list(wanted),
    )
    for (snapshot,) in issues:
        for chosen in json.loads(snapshot):
            item = wanted.get(chosen["event_id"])
            if item and "why" in chosen:
                item.update(why=chosen["why"], reason=chosen["reason"])
    return items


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


def annotate(db, event_id, analysis):
    """Keep a reading aid with its event, where search can find it too."""
    with store.transaction(db):
        db.execute("UPDATE events SET analysis=? WHERE id=?", (store.dumps(analysis), event_id))
        reindex(db, event_id)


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
        "items": recommended(db, found),
        "total": total,
        "page": page,
        "size": size,
        "scope": "僅搜尋已蒐集的資料",
    }


def pool(db, cfg, start, end, topic, official):
    topics = store.configs(db, "topics")
    adjust = learning(db, topics)
    # A project is news when it is new to the reader, not only in the week it was created.
    unseen = """(e.kind='repo' AND e.event_type='created' AND e.collected>=? AND e.collected<?
        AND e.published>=? AND json_extract(e.body,'$.meta.stars')>=?
        AND NOT EXISTS(SELECT 1 FROM included x JOIN digests d ON d.id=x.digest_id
        WHERE x.event_id=e.id AND d.end<?))"""
    late = [iso(start), iso(end), iso(start - YEAR), cfg.repo_min_stars, iso(end)]
    sql = BASE + f" WHERE e.published<? AND (e.published>=? OR {unseen})"
    args = [iso(end), iso(start), *late]
    if official:
        sql = (
            BASE
            + f""" WHERE e.published<? AND (e.published>=? OR {unseen} OR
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
            project = row["kind"] == "repo" and row["event_type"] == "created"
            note = "較早建立的專案，第一次介紹給你。" if project else "較早發布，這週補上。"
            obj["reason"] = note + obj["reason"]
        yield obj
