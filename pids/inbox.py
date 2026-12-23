"""Read the Discord channel back: reactions save items, messages queue follow-up searches.

Discord keeps the messages and reactions, so nothing is lost while this computer is off.
Each poll continues from the last message handled. Nothing here needs a gateway
connection or an open port. Messages sent before the first poll are ignored.
"""

import logging
import os
import re
import time
from datetime import timedelta
from urllib.parse import quote

import httpx

from . import db as store
from . import library, watch
from .schema import iso, now

log = logging.getLogger(__name__)

STATE = "discord_inbox"
API = "https://discord.com/api/v10/channels/"
PAGE = 100
MAX_PAGES = 5
MAX_TERMS = 5
MAX_LENGTH = 100
TRACK = timedelta(days=30)
EPOCH = 1420070400000  # Discord IDs count milliseconds from 2015-01-01.
DONE, UNCLEAR = "✅", "❓"
_MARKUP = re.compile(r"<(?:@[!&]?|#|a?:\w+:)\d+>")
_CONTENT = ("content", "attachments", "embeds", "components", "sticker_items", "poll")


class InboxError(ValueError):
    """Shown in the settings page. Never include the token or message text."""


def snowflake(stamp) -> int:
    return max(0, int(stamp.timestamp() * 1000) - EPOCH) << 22


def status(db) -> dict:
    state = store.get(db, STATE, {})
    return {"checked": state.get("checked"), "error": state.get("error", "")}


def _request(client, method, path, **params):
    for attempt in range(2):
        response = client.request(method, API + path, params=params or None)
        if response.status_code != 429 or attempt:
            return response
        try:
            wait = float(response.json().get("retry_after", 1))
        except (ValueError, AttributeError, TypeError):
            wait = 1.0
        time.sleep(min(max(wait, 0.5), 5))
    raise AssertionError("unreachable")


def _messages(client, channel, **params) -> list[dict]:
    response = _request(client, "GET", f"{channel}/messages", limit=PAGE, **params)
    if not response.is_success:
        hint = {
            401: "請檢查 Bot Token",
            403: "請給 Bot 檢視頻道與讀取訊息歷史的權限",
            404: "請檢查頻道 ID",
            429: "已達頻率上限，稍後會再試",
        }.get(response.status_code, "稍後會再試")
        raise InboxError(f"讀取 Discord 失敗（HTTP {response.status_code}），{hint}。")
    return sorted(response.json(), key=lambda m: int(m["id"]))


def terms(content: str) -> list[str]:
    """One search term per line. Links and long prose are not usable as keywords."""
    lines = [" ".join(_MARKUP.sub(" ", line).split()) for line in content.splitlines()]
    lines = [re.sub(r"^[-*•]\s+", "", line) for line in lines]
    return [
        line
        for line in lines
        if line and len(line) <= MAX_LENGTH and not re.search(r"https?://", line)
    ][:MAX_TERMS]


def _acknowledge(client, channel, message_id, emoji):
    # A courtesy only: the Bot may lack the permission to add reactions.
    try:
        _request(client, "PUT", f"{channel}/messages/{message_id}/reactions/{quote(emoji)}/@me")
    except httpx.HTTPError:
        log.info("Discord 回應表符未送出")


def _requests(db, client, channel, state) -> int:
    """Queue what the user typed, oldest first, saving the position after each message."""
    added = 0
    for _ in range(MAX_PAGES):
        page = _messages(client, channel, after=state["after"])
        for message in page:
            person = not (message.get("author") or {}).get("bot") and not message.get("webhook_id")
            if person and message.get("type", 0) in (0, 19):
                if not any(message.get(field) for field in _CONTENT):
                    # Without the intent Discord blanks the text. Keep the position so
                    # these messages are handled once the user turns it on.
                    raise InboxError(
                        "讀不到訊息內容，請到 Discord Developer Portal 的 Bot 頁面"
                        "開啟 Message Content Intent。"
                    )
                if message.get("content"):
                    queued = 0
                    for term in terms(message["content"]):
                        try:
                            watch.add(db, term)
                            queued += 1
                        except ValueError:
                            continue
                    _acknowledge(client, channel, message["id"], DONE if queued else UNCLEAR)
                    added += queued
            state["after"] = message["id"]
            store.put(db, STATE, state)
        if len(page) < PAGE:
            break
    return added


def _reacted(message) -> bool:
    return any(r.get("count", 0) > bool(r.get("me")) for r in message.get("reactions") or [])


def _reactions(db, client, channel, stamp) -> int:
    """Save each item whose message has a reaction. Handled once, so unsaving later sticks."""
    waiting = {
        row["message_id"]: row["item_id"]
        for row in db.execute(
            "SELECT message_id,item_id FROM discord_posts WHERE channel=? AND reacted=0 AND created>=?",
            (channel, iso(stamp - TRACK)),
        )
    }
    if not waiting:
        return 0
    oldest = min(map(int, waiting))
    saved, params = 0, {}
    for _ in range(MAX_PAGES):
        page = _messages(client, channel, **params)
        if not page and not params:
            raise InboxError("讀不到頻道訊息，請給 Bot「讀取訊息歷史」權限。")
        for message in page:
            item_id = waiting.get(message["id"])
            if item_id is not None and _reacted(message):
                library.feedback(db, item_id, {"saved": True})
                db.execute(
                    "UPDATE discord_posts SET reacted=1 WHERE message_id=?", (message["id"],)
                )
                saved += 1
        if len(page) < PAGE or int(page[0]["id"]) <= oldest:
            break
        params = {"before": page[0]["id"]}
    return saved


def poll(db, stamp=None) -> dict:
    """One round. Safe to repeat, and safe beside a running sync: every write is short."""
    stamp = stamp or now()
    cfg = store.settings(db)
    token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    channel = cfg.discord_channel
    result = {"saved": 0, "queued": 0}
    if not (cfg.discord_inbox and channel and token):
        return result
    state = store.get(db, STATE, {})
    if state.get("channel") != channel:
        state = {"channel": channel, "after": str(snowflake(stamp))}
    error = ""
    try:
        with httpx.Client(
            timeout=15,
            trust_env=False,
            follow_redirects=False,
            headers={"Authorization": f"Bot {token}"},
        ) as client:
            result["saved"] = _reactions(db, client, channel, stamp)
            result["queued"] = _requests(db, client, channel, state)
    except InboxError as exc:
        error = str(exc)
    except (httpx.HTTPError, UnicodeError):
        error = "無法連線至 Discord，稍後會再試。"
    except (ValueError, KeyError, TypeError, AttributeError):
        error = "Discord 回應格式異常，稍後會再試。"
    if error and error != state.get("error"):
        log.warning("%s", error)
    if any(result.values()):
        log.info("Discord：收藏 %d 則、待查 %d 項", result["saved"], result["queued"])
    store.put(db, STATE, state | {"checked": iso(stamp), "error": error})
    return result
