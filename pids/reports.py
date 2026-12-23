"""Build immutable digests; attach personal feedback only when reading."""

import json
import logging
import re
from collections import Counter
from datetime import datetime
from html import escape, unescape
from urllib.parse import urlsplit

from . import ai, library, notify, translate, watch
from . import db as store
from .ranking import DISCOVERY, NEWS, kinship, select, signs, title_words
from .schema import TZ, WEEK, Feedback, iso

log = logging.getLogger(__name__)
GROUPS = {
    "news": "官方消息",
    "paper": "論文",
    "repo": "開源專案",
    "discovery": "意外發現",
}
EVENTS = {
    "published": "發布",
    "created": "專案建立",
    "release": "新版發布",
    "revision": "論文修訂",
    "shared": "社群分享",
}


_POINTS = re.compile(r"^(?:前期補收 · )?命中 (.+?) · 相關 .*$")


def local(value):
    return datetime.fromisoformat(value).astimezone(TZ)


def text(value):
    value = escape(" ".join(str(value).split()), quote=False)
    return re.sub(r"([\\\[\]*_~\x60|#])", r"\\\1", value)


def bullets(values):
    if isinstance(values, str):
        values = [values]
    return "\n".join("- " + text(v) for v in values if str(v).strip())


def heading(it):
    return it.get("display_title") or it["title"]


def links(it):
    labels = []
    for url in dict.fromkeys([it["url"], *it["links"]]):
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        name = {"github.com": "GitHub", "arxiv.org": "論文", "news.ycombinator.com": "HN 討論"}.get(
            host, "相關連結"
        )
        labels.append((name if labels else "原文", url))
    return " · ".join(f"[{name}](<{url}>)" for name, url in labels[:4])


def byline(it):
    created = it["kind"] == "repo" and it["event_type"] == "created"
    date = f"{local(it['published']):{'%Y/%m/%d 建立' if created else '%m/%d'}}"
    parts = [GROUPS.get(it["kind"], it["kind"]), it["source"], date]
    if it["event_type"] in ("release", "revision"):
        parts.append(f"{EVENTS[it['event_type']]} {it['version']}".strip())
    if it["kind"] == "repo" and (stars := it["meta"].get("stars")):
        parts.append(f"{int(stars):,} 星")
    return " · ".join(map(text, parts))


def story(it):
    """What happened and why it matters, shared by the digest file and Discord."""
    lines = [text(it["summary"]) or "來源未提供摘要。"]
    for k, v in it["details"].items():
        if isinstance(v, list):
            if points := bullets(v):
                lines.append(f"**{text(k)}**\n{points}")
        else:
            lines.append(f"**{text(k)}**　{text(v)}")
    return lines


def glossary(terms):
    return "\n".join(f"- **{text(t['term'])}**：{text(t['meaning'])}" for t in terms)


def spoilers(terms):
    """Explanations that stay hidden in Discord until the reader clicks them."""
    if not terms:
        return []
    return [
        "**名詞解釋**（點黑色區塊看）\n"
        + "\n".join(f"- {text(t['term'])} ||{text(t['meaning'])}||" for t in terms)
    ]


def entry(it):
    lines = [f"""<a id="item-{it["id"]}"></a>\n\n### {text(heading(it))}""", byline(it)]
    lines += story(it)
    if heading(it) != it["title"]:
        lines.append("原題　" + text(it["title"]))
    if it.get("terms"):
        lines.append("**名詞解釋**\n" + glossary(it["terms"]))
    lines.append(links(it))
    lines.append(f"**為什麼推薦**　{text(it['reason'])}")
    lines.append(f"*{text(it['basis'])}*")
    return lines


REPLIES = "你搜尋過的關鍵字"


def replies(d):
    """Answers to the terms the user queued from an empty search, one line each."""
    lines = []
    for entry in d.get("answers") or []:
        line = f"- **{text(entry['term'])}**：{text(watch.answer(entry))}"
        if entry["items"]:
            found = "、".join(f"[{text(i['title'])}](<{i['url']}>)" for i in entry["items"])
            line += "，例如 " + found
        lines.append(line)
    return "\n".join(lines)


def post(it):
    """One item as one Discord message."""
    lines = [
        f"**{text(section_of(it))}** · {byline(it)}\n### {text(heading(it))}",
        f"**為什麼推薦**　{text(it['reason'])}",
        *story(it),
        *spoilers(it.get("terms")),
        links(it),
    ]
    return unescape("\n".join(lines))


def quick(d):
    """One line per item, to read in a minute."""
    lead, seen = [], Counter()
    for it in ordered(d):
        section = section_of(it)
        if seen[section] < (3 if section == NEWS else 1):
            seen[section] += 1
            lead.append(it)
    return "\n".join("- " + text(heading(it)) for it in lead)


def posts(d, cfg):
    """The digest for Discord: an opening message, then one message per item."""
    title = "蒐集失敗" if d["status"] == "failed" else "科技週報"
    lines = [f"# {title} {local(d['start']):%m/%d} – {local(d['end']):%m/%d}"]
    if d["failures"]:
        lines.append("部分來源缺漏　" + "、".join(map(text, d["failures"])))
    if d["items"]:
        lines.append("**一分鐘看完**\n" + quick(d))
        if cfg.discord_inbox:
            lines.append("-# 對任一則按表符就會收藏。在這裡輸入關鍵字，會列入補搜清單。")
    elif d["status"] != "failed":
        lines.append("這段期間沒有符合推薦條件的項目。")
    body = []
    items = ordered(d)
    for block in d.get("sections") or []:
        if block["events"]:
            lead = f"## {text(block['topic'])} · 本週大事\n{bullets(block['events'])}"
            basis = [f"-# {text(block['basis'])}"] if block["basis"] else []
            parts = [lead, *spoilers(block.get("terms")), *basis]
            body.append((None, unescape("\n".join(parts))))
        body += [(it["id"], post(it)) for it in items if section_of(it) == block["topic"]]
    if not d.get("sections"):
        body = [(it["id"], post(it)) for it in items]
    if d.get("answers"):
        body.insert(0, (None, unescape(f"## {REPLIES}\n{replies(d)}")))
    return [(None, unescape("\n\n".join(lines))), *body]


def ordered(d):
    """Items in the order of the digest's sections."""
    names = [block["topic"] for block in d.get("sections") or []]
    return sorted(
        d["items"],
        key=lambda it: names.index(section_of(it)) if section_of(it) in names else len(names),
    )


def section_of(item):
    if "section" in item:
        return item["section"] or DISCOVERY
    if item["kind"] == "discovery" or not item.get("topics"):
        return DISCOVERY
    return item["topics"][0]


def render(d):
    lines = [
        "# 本週科技週報",
        f"{local(d['start']):%Y/%m/%d %H:%M} 至 {local(d['end']):%Y/%m/%d %H:%M}（台灣時間，不含截止）",
    ]
    if d["failures"]:
        lines.append(
            ("**蒐集失敗**" if d["status"] == "failed" else "**部分來源缺漏**")
            + "　"
            + "、".join(map(text, d["failures"]))
        )
    if not d["items"] and d["status"] != "failed":
        lines.append("這段期間沒有符合推薦條件的項目。")
    if d["items"]:
        lines.append("## 一分鐘看完\n\n" + quick(d))
    if d.get("answers"):
        lines.append(f"## {REPLIES}\n\n" + replies(d))
    for block in d.get("sections") or []:
        entries = [it for it in d["items"] if section_of(it) == block["topic"]]
        if not entries and not block["events"]:
            continue
        lines.append("## " + text(block["topic"]))
        if block["events"]:
            lines.append("**本週大事**\n" + bullets(block["events"]))
            if block.get("terms"):
                lines.append("**名詞解釋**\n" + glossary(block["terms"]))
            if block["basis"]:
                lines.append("*" + text(block["basis"]) + "*")
        for it in entries:
            lines.extend(entry(it))
    return "\n\n".join(lines) + "\n"


OVERVIEW = 60


def survey(name, collected):
    """Everything collected in one category, best first."""
    if name == NEWS:
        found = [it for it in collected if it["kind"] == "news"]
    else:
        found = [it for it in collected if name in it["topics"] and it["kind"] != "news"]
    return sorted(found, key=lambda it: (it["score"], it["published"]), reverse=True)


def sample(found, size=OVERVIEW):
    """A readable share of the week that keeps the mix of papers, projects and finds."""
    kinds = {}
    for it in found:
        kinds.setdefault(it["kind"], []).append(it)
    result = []
    while len(result) < size and any(kinds.values()):
        for entries in kinds.values():
            if entries and len(result) < size:
                result.append(entries.pop(0))
    return result


def tally(found, total):
    """An overview by counting, for when no model is available."""
    words = Counter(w for it in found for w in title_words(it["title"]))
    common = [w for w, n in words.most_common(6) if n > 1]
    counts = "、".join(f"{GROUPS.get(k, k)} {n} 則" for k, n in total.items())
    lines = [f"本週共蒐集 {counts}。"]
    if common:
        lines.append("標題最常出現的詞：" + "、".join(common) + "。")
    return lines


def sections(items, collected, topics, cfg, db):
    """News, then followed topics by priority, then the odd find.

    Each category opens with the week's overview of everything collected in it, not only
    of the items chosen for the digest.
    """
    order = [t.name for t in sorted(topics, key=lambda t: -t.priority) if t.enabled]
    present = {section_of(it) for it in items}
    blocks = []
    for name in dict.fromkeys([NEWS, *order, *sorted(present - {DISCOVERY})]):
        found = survey(name, collected)
        if not found and name not in present:
            continue
        total = dict(Counter(it["kind"] for it in found))
        shown = sample(found)
        week = ai.overview(name, shown, total, cfg, db)
        if week:
            scope = f"，取最相關的 {len(shown)} 則" if len(found) > len(shown) else ""
            basis = f"AI 依本週蒐集的 {len(found):,} 則情報整理{scope}"
        else:
            week = {"events": tally(found, total), "terms": []}
            basis = "未使用 AI，依蒐集數量統計"
        blocks.append({"topic": name, **week, "basis": basis})
    if DISCOVERY in present:
        blocks.append({"topic": DISCOVERY, "events": [], "terms": [], "basis": ""})
    return blocks


def justify(selected, collected, topics, cfg, db):
    """Say why each item was chosen: what makes it interesting, then the tie to past likes.

    The tie is worked out here and never sent to a model.
    """
    favourites = library.liked(db, topics) if cfg.learn else []
    known = {sign for _, phrases, words in favourites for sign in phrases | words}
    frequency = Counter()
    if known:
        for item in collected:
            phrases, words = signs(item, topics)
            frequency.update(known & (phrases | words))
    for item in selected:
        item.setdefault("why", "")
        tie = kinship(item, favourites, frequency, len(collected), topics) if favourites else ""
        item["reason"] = (item["why"] or item["reason"]) + tie


def history(db):
    return [
        dict(r) | {"failures": json.loads(r["failures"])}
        for r in db.execute(
            "SELECT id,start,end,version,created,status,count,failures FROM digests ORDER BY end DESC,version DESC"
        )
    ]


def fetch(db, digest_id=None):
    if digest_id is None:
        row = db.execute("SELECT * FROM digests ORDER BY end DESC,version DESC LIMIT 1").fetchone()
        if not row:
            return None
    else:
        row = db.execute("SELECT * FROM digests WHERE id=?", (digest_id,)).fetchone()
        if not row:
            raise LookupError("找不到週報")
    result = dict(row)
    result["items"] = json.loads(result.pop("snapshot"))
    result["failures"] = json.loads(row["failures"])
    blocks = db.execute(
        "SELECT body FROM digest_sections WHERE digest_id=?", (row["id"],)
    ).fetchone()
    result["sections"] = json.loads(blocks[0]) if blocks else []
    answers = db.execute(
        "SELECT body FROM digest_answers WHERE digest_id=?", (row["id"],)
    ).fetchone()
    result["answers"] = json.loads(answers[0]) if answers else []
    for item in result["items"]:
        # Issues before the plain-language reasons listed keyword hits and points.
        item["reason"] = _POINTS.sub(r"提到你關注的 \1。", item["reason"])
        raw = db.execute("SELECT feedback FROM items WHERE id=?", (item["id"],)).fetchone()
        item["feedback"] = Feedback.model_validate_json(raw[0] if raw else "{}").model_dump()
    return result


def archive(digest):
    target = archived(digest)
    target.parent.mkdir(exist_ok=True)
    if not target.exists():
        tmp = target.with_suffix(".tmp")
        tmp.write_text(digest["markdown"], encoding="utf-8")
        tmp.replace(target)
    return target


def archived(digest):
    name = f"{local(digest['end']):%Y-%m-%d-%H%M}-v{digest['version']}.md"
    return store.folder() / "digests" / name


def delete(db, digest_id):
    """Drop one digest; its events become eligible for later issues again."""
    with store.transaction(db):
        row = db.execute("SELECT end,version FROM digests WHERE id=?", (digest_id,)).fetchone()
        if not row:
            raise LookupError("找不到週報")
        for table in ("included", "digest_sections", "digest_answers"):
            db.execute(f"DELETE FROM {table} WHERE digest_id=?", (digest_id,))
        db.execute("DELETE FROM digests WHERE id=?", (digest_id,))
    archived(row).unlink(missing_ok=True)


def generate(db, start, end, topic="", official=False, regenerate=False):
    version = 0
    if official:
        existing = db.execute(
            "SELECT id,version,start FROM digests WHERE end=? ORDER BY version DESC LIMIT 1",
            (iso(end),),
        ).fetchone()
        if existing and not regenerate:
            result = fetch(db, existing["id"])
            archive(result)
            return result
        if existing:
            start = local(existing["start"])
        version = existing["version"] + 1 if existing else 1
    cfg = store.settings(db)
    health = [s for s in store.listing(db, "sources") if s["enabled"]]
    failures = [s["name"] for s in health if s["error"] or not s["last_success"]]
    if not health:
        failures = ["尚未啟用資料來源"]
    status = "failed" if len(failures) >= len(health) else "partial" if failures else "ok"
    projects = [p.model_dump() for p in store.configs(db, "projects")]
    topics = store.configs(db, "topics")
    collected = list(library.pool(db, cfg, start, end, topic, official))
    selected = select(
        collected,
        cfg,
        lambda name, offered, limit: ai.choose(
            offered,
            limit,
            cfg.model_dump(),
            db,
            {NEWS: "news", DISCOVERY: "find"}.get(name, "topic"),
        ),
    )
    justify(selected, collected, topics, cfg, db)
    items = []
    for item in selected:
        try:
            if (item.get("meta") or {}).get("network") == "x":
                analysis = library.basic(item)
            else:
                analysis = ai.summarize(item, cfg.model_dump(), projects, db)
            analysis = translate.enrich(item, analysis)
        except Exception as exc:  # noqa: BLE001 - guarantee the non-AI edition
            log.error("AI fallback: %s", type(exc).__name__)
            analysis = library.basic(item)
        item.pop("error", None)
        item.update(analysis)
        library.annotate(db, item["event_id"], analysis)
        items.append(library.clean(item))
    if not items and status == "ok":
        status = "empty"
    result = {
        "id": 0,
        "start": iso(start),
        "end": iso(end),
        "created": iso(),
        "version": version,
        "status": status,
        "failures": failures,
        "count": len(items),
        "items": items,
    }
    result["sections"] = sections(items, collected, topics, cfg.model_dump(), db)
    result["answers"] = watch.answers(db, start, end)
    if official and version > 1:
        # A new version of an issue keeps the found terms the earlier one already reported.
        earlier = fetch(db, existing["id"])["answers"]
        named = {a["term"].casefold() for a in result["answers"]}
        kept = [a for a in earlier if a["status"] == "found" and a["term"].casefold() not in named]
        result["answers"] = kept + result["answers"]
    result["markdown"] = render(result)
    if official:
        with store.transaction(db):
            snapshot = [{k: v for k, v in it.items() if k != "feedback"} for it in items]
            result["id"] = db.execute(
                """INSERT INTO digests(start,end,created,version,status,count,failures,snapshot,markdown)
               VALUES(:start,:end,:created,:version,:status,:count,:errors,:snapshot,:markdown)""",
                result | {"errors": store.dumps(failures), "snapshot": store.dumps(snapshot)},
            ).lastrowid
            db.execute(
                "INSERT INTO digest_sections VALUES(?,?)",
                (result["id"], store.dumps(result["sections"])),
            )
            db.execute(
                "INSERT INTO digest_answers VALUES(?,?)",
                (result["id"], store.dumps(result["answers"])),
            )
            watch.reported(db, result["answers"])
            db.executemany(
                "INSERT INTO included VALUES(?,?)",
                [(result["id"], eid) for item in selected for eid in item["_events"]],
            )
        archive(result)
    return result


def publish(db, end, regenerate=False):
    previous = db.execute("SELECT max(end) FROM digests WHERE end<?", (iso(end),)).fetchone()[0]
    return generate(
        db, local(previous) if previous else end - WEEK, end, official=True, regenerate=regenerate
    )


def deliver(db, channel, period, subject, body, automatic=False):
    """Automatic delivery never sends a period twice. A manual send always goes out."""
    with store.transaction(db):
        row = db.execute(
            "SELECT state FROM deliveries WHERE period=? AND channel=?", (period, channel)
        ).fetchone()
        if row and automatic:
            return {
                "sent": "此期已送出",
                "sending": "前次發送狀態未確認，請檢查管道",
                "failed": "請手動重試",
            }[row["state"]]
        db.execute(
            "INSERT OR REPLACE INTO deliveries VALUES(?,?,'sending',?,'')", (period, channel, iso())
        )

    def record(item_id, channel_id, message_id):
        # Reactions to this message are read back later, see inbox.py.
        db.execute(
            """INSERT OR IGNORE INTO discord_posts(message_id,channel,item_id,created)
               SELECT ?,?,id,? FROM items WHERE id=?""",
            (message_id, channel_id, iso(), item_id),
        )

    try:
        notify.send(channel, subject, body, store.settings(db).model_dump(), record)
    except Exception as exc:  # noqa: BLE001 - persist delivery state even on transport failure
        message = str(exc) if isinstance(exc, ValueError) else "傳送失敗，請確認管道設定"
        db.execute(
            "UPDATE deliveries SET state='failed',updated=?,message=? WHERE period=? AND channel=?",
            (iso(), message, period, channel),
        )
        raise ValueError(message) from None
    db.execute(
        "UPDATE deliveries SET state='sent',updated=? WHERE period=? AND channel=?",
        (iso(), period, channel),
    )
    return "已再次送出" if row and row["state"] == "sent" else "已送出"


def send_digest(db, digest, channel, automatic=False):
    label = "蒐集失敗" if digest["status"] == "failed" else "科技週報"
    return deliver(
        db,
        channel,
        digest["end"],
        f"Pulsar · {local(digest['end']):%Y/%m/%d} {label}",
        posts(digest, store.settings(db)),
        automatic,
    )
