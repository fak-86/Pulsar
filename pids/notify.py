"""One delivery attempt per channel. The digest service owns durable deduplication.

A digest arrives as one Discord message per item, so each item can get its own reaction.
"""

import hashlib
import html
import os
import re
import time

import httpx

LIMIT = 1900  # UTF-16 code units; Discord allows 2,000 characters per message.
_ANCHOR = re.compile(r'^<a id="item-[0-9]+"></a>\n*', re.MULTILINE)
_INTERNAL = re.compile(r"\[([^\]\n]+)\]\(#[^)]+\)")


def _size(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _cut(text: str, limit: int) -> list[str]:
    """Split an oversized block on lines, then hard-cut a line that is still too long."""
    pieces, current = [], ""
    for line in text.split("\n"):
        while _size(line) > limit:
            head = line.encode("utf-16-le")[: limit * 2].decode("utf-16-le", "ignore")
            if current:
                pieces.append(current)
                current = ""
            pieces.append(head)
            line = line[len(head) :]
        candidate = current + "\n" + line if current else line
        if _size(candidate) > limit:
            pieces.append(current)
            candidate = line
        current = candidate
    return [p for p in [*pieces, current] if p.strip()]


def clip(text: str, limit: int = LIMIT) -> list[str]:
    """One post, split only when it is over Discord's length limit."""
    return _cut(text, limit) if _size(text) > limit else [text]


def messages(subject: str, markdown: str, limit: int = LIMIT) -> list[str]:
    """Plain notices as Discord markdown, split between paragraphs where needed."""
    text = html.unescape(_INTERNAL.sub(r"\1", _ANCHOR.sub("", markdown)))
    blocks = [b.strip() for b in re.split(r"\n{2,}", f"**{subject}**\n\n{text}") if b.strip()]
    result, current = [], ""
    for block in blocks:
        for part in clip(block, limit):
            candidate = current + "\n\n" + part if current else part
            if current and _size(candidate) > limit:
                result.append(current)
                candidate = part
            current = candidate
    if current:
        result.append(current)
    return result


def _post(client: httpx.Client, url: str, token: str, payload: dict) -> httpx.Response:
    for attempt in range(3):
        response = client.post(url, headers={"Authorization": f"Bot {token}"}, json=payload)
        if response.status_code != 429 or attempt == 2:
            return response
        try:
            wait = float(response.json().get("retry_after", 1))
        except (ValueError, AttributeError):
            wait = 1.0
        time.sleep(min(max(wait, 0.5), 10))
    raise AssertionError("unreachable")


def _discord(subject: str, body: str | list, settings: dict, record=None) -> None:
    channel_id = str(settings.get("discord_channel", "")).strip()
    token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if not re.fullmatch(r"[0-9]{1,20}", channel_id) or not token:
        raise ValueError("請設定 Discord 頻道 ID 與 Bot Token。")
    url = f"https://discord.com/api/v10/channels/{channel_id}/messages"
    if isinstance(body, str):
        chunks = [(None, text) for text in messages(subject, body)]
    else:
        chunks = [(item_id, part) for item_id, text in body for part in clip(text)]
    sent = 0
    try:
        with httpx.Client(timeout=25, trust_env=False, follow_redirects=False) as client:
            for index, (item_id, content) in enumerate(chunks):
                seed = f"{channel_id}\n{subject}\n{index}\n{content}"
                payload = {
                    "content": content,
                    "allowed_mentions": {"parse": []},
                    "flags": 4,  # SUPPRESS_EMBEDS
                    "nonce": hashlib.sha256(seed.encode()).hexdigest()[:24],
                    "enforce_nonce": True,
                }
                response = _post(client, url, token, payload)
                if not response.is_success:
                    break
                sent += 1
                if record and item_id is not None:
                    try:
                        record(item_id, channel_id, str(response.json()["id"]))
                    except (ValueError, KeyError, TypeError):
                        pass  # Delivered. Only reactions to this one message are not tracked.
    except (httpx.HTTPError, UnicodeError):
        raise ValueError(
            f"Discord 傳送未確認（已送出 {sent}/{len(chunks)} 則），請檢查網路及頻道紀錄後再試。"
        ) from None
    if sent < len(chunks):
        hint = {
            401: "請檢查 Bot Token",
            403: "請檢查 Bot 的檢視頻道及傳送訊息權限",
            404: "請檢查頻道 ID",
            429: "已達頻率上限，請稍後再試",
        }.get(response.status_code, "請檢查頻道與機器人設定")
        done = f"，已送出 {sent}/{len(chunks)} 則" if sent else ""
        raise ValueError(f"Discord 傳送失敗（HTTP {response.status_code}{done}），{hint}。")


def send(channel: str, subject: str, body: str | list, settings: dict, record=None) -> None:
    """Send an explicitly requested notification or test. Never switch channels.

    `body` is markdown, or a list of (item id or None, text) posts. `record` is called with
    the item id, channel and message id of every delivered item post.
    """
    if channel != "discord":
        raise ValueError("不支援此通知管道。")
    subject = " ".join(subject.split())[:200]
    _discord(subject, body, settings, record)
