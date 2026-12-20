"""One delivery attempt per channel. The digest service owns durable deduplication."""

import hashlib
import json
import os
import re

import httpx

_ITEM = re.compile(r'^<a id="(item-[0-9]+)"></a>$', re.MULTILINE)
_ORIGINAL = re.compile(r"^\[原始來源\]\(<(https?://[^\s<>]+)>\)", re.MULTILINE)


def _external_links(markdown: str) -> str:
    """Make digest highlights work outside the archive using only their original source."""
    parts = _ITEM.split(markdown)
    for index in range(1, len(parts), 2):
        anchor, section = parts[index : index + 2]
        if source := _ORIGINAL.search(section):
            parts[0] = parts[0].replace(f"](#{anchor})", f"](<{source[1]}>)")
    return "".join(parts[::2])


def _preview(subject: str, markdown: str) -> str:
    text = _external_links(markdown)
    if "## 本週重點" in text:
        intro, heading, list_body = text.removeprefix("# 本週科技週報").partition("## 本週重點")
        text = intro + heading + list_body.split("\n## ", 1)[0]
    text = re.sub(r"\[([^\]\n]+)\]\(#[^)]+\)", r"\1", text).strip()
    body = f"**{subject}**\n{text}"
    # Stay below Discord's 2,000-character limit even for astral code points.
    encoded = body.encode("utf-16-le")
    if len(encoded) > 3800:
        body = encoded[:3800].decode("utf-16-le", "ignore").rstrip() + "…"
    return body + "\n\n完整內容見附件 pulsar.md"


def _discord(subject: str, markdown: str, settings: dict) -> None:
    channel_id = str(settings.get("discord_channel", "")).strip()
    token = os.getenv("DISCORD_BOT_TOKEN", "").strip()
    if not re.fullmatch(r"[0-9]{1,20}", channel_id) or not token:
        raise ValueError("請設定 Discord 頻道 ID 與 Bot Token。")
    nonce = hashlib.sha256(f"{channel_id}\n{subject}\n{markdown}".encode()).hexdigest()[:24]
    payload = {
        "content": _preview(subject, markdown),
        "allowed_mentions": {"parse": []},
        "flags": 4,  # SUPPRESS_EMBEDS
        "nonce": nonce,
        "enforce_nonce": True,
    }
    try:
        with httpx.Client(timeout=25, trust_env=False, follow_redirects=False) as client:
            response = client.post(
                f"https://discord.com/api/v10/channels/{channel_id}/messages",
                headers={"Authorization": f"Bot {token}"},
                data={"payload_json": json.dumps(payload, ensure_ascii=False)},
                files={"files[0]": ("pulsar.md", markdown.encode(), "text/markdown")},
            )
    except (httpx.HTTPError, UnicodeError):
        raise ValueError("Discord 傳送未確認，請檢查網路及頻道紀錄後再試。") from None
    if not response.is_success:
        hint = {
            401: "請檢查 Bot Token",
            403: "請檢查 Bot 的檢視頻道、傳送訊息及附加檔案權限",
            404: "請檢查頻道 ID",
            429: "已達頻率上限，請稍後再試",
        }.get(response.status_code, "請檢查頻道與機器人設定")
        raise ValueError(f"Discord 傳送失敗（HTTP {response.status_code}），{hint}。")


def send(channel: str, subject: str, markdown: str, settings: dict) -> None:
    """Send an explicitly requested notification or test. Never switch channels."""
    if channel != "discord":
        raise ValueError("不支援此通知管道。")
    subject = " ".join(subject.split())[:200]
    _discord(subject, markdown, settings)
