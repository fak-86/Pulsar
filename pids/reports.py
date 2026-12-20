"""Build immutable digests; attach personal feedback only when reading."""

import json
import logging
import re
from datetime import datetime
from html import escape

from . import ai, library, notify, translate
from . import db as store
from .ranking import select
from .schema import TZ, WEEK, Feedback, iso

log = logging.getLogger(__name__)
GROUPS = {
    "news": "AI 技術進展",
    "paper": "值得讀的論文",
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


def local(value):
    return datetime.fromisoformat(value).astimezone(TZ)


def text(value):
    value = escape(" ".join(str(value).split()), quote=False)
    return re.sub(r"([\\\[\]*_~\x60|#])", r"\\\1", value)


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
        lines.append("## 本週重點")
        lines.append(
            "\n".join(
                f"{i}. [{text(item.get('display_title') or item['title'])}](#item-{item['id']})"
                for i, item in enumerate(d["items"][:5], 1)
            )
        )
    for kind, label in GROUPS.items():
        entries = [item for item in d["items"] if item["kind"] == kind]
        if entries:
            lines.append("## " + label)
        for it in entries:
            lines.append(f"""<a id="item-{it["id"]}"></a>\n\n### {text(it["title"])}""")
            if it.get("display_title"):
                lines.append("**" + text(it["display_title"]) + "**")
            event = EVENTS.get(it["event_type"], it["event_type"])
            lines.append(
                f"{local(it['published']):%Y/%m/%d} · {text(it['source'])} · {text(event)} {text(it['version'])}"
            )
            lines.append(text(it["summary"]) or "來源未提供摘要。")
            for k, v in it["details"].items():
                lines.append(f"**{text(k)}**　{text(v)}")
            if kind == "repo":
                lines.append("**授權**　" + text(it["meta"].get("license") or "尚未確認"))
                if not it["details"]:
                    lines.append("**安裝與硬體條件**　尚未確認，請查看專案說明。")
            if kind == "paper":
                has_repo = any(link.startswith("https://github.com/") for link in it["links"])
                lines.append(
                    "**程式碼**　"
                    + ("來源含 GitHub 連結，請核對是否為官方實作。" if has_repo else "尚未確認。")
                )
            lines.append(f"**推薦依據**　{text(it['reason'])}（{it['score']:g} 分）")
            lines.append("**整理依據**　" + text(it["basis"]))
            lines.append(
                " · ".join(
                    f"[{'原始來源' if not j else '相關連結 ' + str(j)}](<{url}>)"
                    for j, url in enumerate([it["url"], *it["links"]])
                )
            )
    return "\n\n".join(lines) + "\n"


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
    for item in result["items"]:
        raw = db.execute("SELECT feedback FROM items WHERE id=?", (item["id"],)).fetchone()
        item["feedback"] = Feedback.model_validate_json(raw[0]).model_dump()
    return result


def archive(digest):
    path = store.folder() / "digests"
    path.mkdir(exist_ok=True)
    target = path / f"{local(digest['end']):%Y-%m-%d-%H%M}-v{digest['version']}.md"
    if not target.exists():
        tmp = target.with_suffix(".tmp")
        tmp.write_text(digest["markdown"], encoding="utf-8")
        tmp.replace(target)
    return target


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
    selected = select(library.pool(db, cfg, start, end, topic, official), cfg)
    items = []
    for item in selected:
        try:
            if item["kind"] == "discovery":
                analysis = library.basic(item)
            else:
                analysis = ai.summarize(item, cfg.model_dump(), projects, db)
            analysis = translate.enrich(item, analysis)
        except Exception as exc:  # noqa: BLE001 - guarantee the non-AI edition
            log.error("AI fallback: %s", type(exc).__name__)
            analysis = library.basic(item)
        item.pop("error", None)
        item.update(analysis)
        with store.transaction(db):
            db.execute(
                "UPDATE events SET analysis=? WHERE id=?", (store.dumps(analysis), item["event_id"])
            )
            library.reindex(db, item["event_id"])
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
    result["markdown"] = render(result)
    if official:
        with store.transaction(db):
            snapshot = [{k: v for k, v in it.items() if k != "feedback"} for it in items]
            result["id"] = db.execute(
                """INSERT INTO digests(start,end,created,version,status,count,failures,snapshot,markdown)
               VALUES(:start,:end,:created,:version,:status,:count,:errors,:snapshot,:markdown)""",
                result | {"errors": store.dumps(failures), "snapshot": store.dumps(snapshot)},
            ).lastrowid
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
    """After an interrupted network call, never risk an automatic double-send."""
    with store.transaction(db):
        row = db.execute(
            "SELECT state FROM deliveries WHERE period=? AND channel=?", (period, channel)
        ).fetchone()
        if row and (row["state"] != "failed" or automatic):
            return {
                "sent": "此期已送出",
                "sending": "前次發送狀態未確認，請檢查管道",
                "failed": "請手動重試",
            }[row["state"]]
        db.execute(
            "INSERT OR REPLACE INTO deliveries VALUES(?,?,'sending',?,'')", (period, channel, iso())
        )
    try:
        notify.send(channel, subject, body, store.settings(db).model_dump())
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
    return "已送出"


def send_digest(db, digest, channel, automatic=False):
    label = "蒐集失敗" if digest["status"] == "failed" else "科技週報"
    return deliver(
        db,
        channel,
        digest["end"],
        f"Pulsar · {local(digest['end']):%Y/%m/%d} {label}",
        digest["markdown"],
        automatic,
    )
