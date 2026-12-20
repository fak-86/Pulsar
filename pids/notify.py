"""One delivery attempt per channel. The digest service owns durable deduplication."""

import hashlib
import json
import os
import re
import smtplib
import ssl
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

import httpx
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

from .schema import public_link


def _address(value: str) -> Address:
    """Accept exactly one bare address, never a list or a display name."""
    try:
        addr = Address(addr_spec=value.strip())
        if addr.username and addr.domain and addr.addr_spec == value.strip():
            return addr
    except (TypeError, ValueError, IndexError, HeaderParseError):
        pass
    raise ValueError("請檢查 Gmail 寄件及收件地址，每欄限填一個完整信箱。")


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


def _email_html(readable: str) -> str:
    """No raw HTML, remote images, inline actions or non-HTTP links from source material."""
    renderer = MarkdownIt("js-default", {"html": False}).disable("image")
    article = BeautifulSoup(renderer.render(readable), "html.parser")
    for link in article.find_all("a"):
        try:
            public_link(link.get("href", ""))
        except ValueError:
            link.unwrap()
    styles = {
        "h1": "font-size:26px;line-height:1.4;color:#102d31;margin:14px 0 6px",
        "h2": "font-size:17px;color:#007366;border-top:1px solid #d8e6e4;padding-top:20px;margin:30px 0 10px",
        "h3": "font-size:18px;line-height:1.5;color:#102d31;margin:24px 0 6px",
        "li": "margin:8px 0",
        "p": "margin:6px 0",
        "a": "color:#006b62;text-decoration:underline",
        "strong": "color:#18373c",
    }
    for tag in article.find_all(list(styles)):
        tag["style"] = styles[tag.name]
    return (
        '<!doctype html><html lang="zh-Hant"><body style="margin:0;background:#f1f5f5">'
        '<div style="max-width:620px;margin:auto;background:#fff;padding:28px;'
        'color:#394e55;font:15px/1.75 Arial,sans-serif;overflow-wrap:anywhere">'
        '<div style="font-size:17px;font-weight:bold;color:#007366">Pulsar</div>'
        f"{article}"
        '<p style="color:#62787d;font-size:13px;margin-top:28px">完整 Markdown 收錄於附件 pulsar.md</p>'
        "</div></body></html>"
    )


def _gmail(subject: str, markdown: str, settings: dict) -> None:
    password = os.getenv("GMAIL_APP_PASSWORD", "").replace(" ", "").strip()
    if not password:
        raise ValueError("尚未設定 Gmail 應用程式密碼。")
    sender = _address(settings.get("gmail_sender", ""))
    recipient = _address(settings.get("gmail_recipient", ""))
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = Address("Pulsar", addr_spec=sender.addr_spec)
    message["To"] = recipient
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain=sender.domain)
    # Keep untrusted content inert in mail clients.
    readable = _external_links(markdown)
    message.set_content(readable, charset="utf-8")
    message.add_alternative(_email_html(readable), subtype="html", charset="utf-8")
    message.add_attachment(
        markdown.encode(), maintype="text", subtype="markdown", filename="pulsar.md"
    )
    try:
        with smtplib.SMTP_SSL(
            "smtp.gmail.com", 465, timeout=25, context=ssl.create_default_context()
        ) as smtp:
            smtp.login(sender.addr_spec, password)
            smtp.send_message(message)
    except smtplib.SMTPAuthenticationError:
        raise ValueError("Gmail 驗證失敗，請檢查寄件信箱與應用程式密碼。") from None
    except smtplib.SMTPRecipientsRefused:
        raise ValueError("Gmail 拒收此地址，請檢查收件信箱。") from None
    except (OSError, UnicodeError):
        raise ValueError("Gmail 傳送未確認，請檢查網路與寄件備份後再試。") from None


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
    if channel not in {"gmail", "discord"}:
        raise ValueError("不支援此通知管道。")
    subject = " ".join(subject.split())[:200]
    if channel == "gmail":
        _gmail(subject, markdown, settings)
    else:
        _discord(subject, markdown, settings)
