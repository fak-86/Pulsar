"""Read only versioned papers hosted on arXiv. Never request article-supplied URLs."""

import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

_IDENTIFIER = re.compile(
    r"(?:arxiv:|https?://(?:www\.)?arxiv\.org/(?:abs|html|pdf)/)"
    r"([0-9]{4}\.[0-9]{4,5}|[a-zA-Z][a-zA-Z.-]*/[0-9]{7})(v[1-9][0-9]*)?(?:\.pdf)?",
    re.IGNORECASE,
)
_LOCK = threading.Lock()
_last_request = 0.0


def identifier(item: dict) -> str | None:
    for raw in (item.get("key"), item.get("url"), item.get("meta", {}).get("pdf_url")):
        found = _IDENTIFIER.fullmatch(str(raw))
        if not found:
            continue
        base, explicit = found.groups()
        version = str(item.get("version") or "").lower().removeprefix("v")
        if re.fullmatch("[1-9][0-9]*", version):
            return f"{base}v{version}"
        return base + (explicit or "")
    return None


def _download(client: httpx.Client, url: str, limit: int) -> bytes:
    global _last_request
    with _LOCK:
        wait = _last_request + 3.1 - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        _last_request = time.monotonic()
        with client.stream("GET", url) as response:
            response.raise_for_status()
            buf = bytearray()
            for chunk in response.iter_bytes(chunk_size=64 * 1024):
                if len(buf) + len(chunk) > limit or time.monotonic() - _last_request > 25:
                    raise ValueError("paper too large")
                buf.extend(chunk)
            return bytes(buf)


def _html(raw: bytes) -> str:
    soup = BeautifulSoup(raw, "html.parser", from_encoding="utf-8")
    article = soup.find("article")
    if not article:
        return ""
    for node in article.select("script,style,nav,footer,.ltx_bibliography,svg"):
        node.decompose()
    return article.get_text(" ", strip=True)


def _pdf(raw: bytes) -> str:
    if not raw.startswith(b"%PDF-"):
        return ""
    # PDF parsing is isolated from the web worker. No shell, disk write, or document action.
    result = subprocess.run(
        [sys.executable, "-I", str(Path(__file__).with_name("ai_pdf.py"))],
        input=raw,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=20,
        check=True,
    )
    return result.stdout.decode("utf-8")


def excerpts(item: dict) -> tuple[str, str]:
    """Return text and an honest basis label, or an empty pair if unavailable."""
    paper = identifier(item)
    if not paper:
        return "", ""
    with httpx.Client(
        timeout=12,
        follow_redirects=False,
        trust_env=False,
        headers={"User-Agent": "Pulsar/1.0 (personal research digest)"},
    ) as client:
        for kind, parser, mb in (("html", _html, 5), ("pdf", _pdf, 18)):
            try:
                raw = _download(client, f"https://arxiv.org/{kind}/{paper}", mb * 1024**2)
                text = " ".join(parser(raw).split())
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code not in (404, 410):
                    break
                continue
            except (ValueError, OSError, subprocess.SubprocessError):
                continue
            except httpx.HTTPError:
                break
            if len(text) >= 800:
                # Bound context size while sampling methods, results and limitations.
                if len(text) > 12000:
                    text = "\n[…]\n".join(
                        text[start : start + 3000]
                        for start in (
                            0,
                            (len(text) - 3000) // 3,
                            (len(text) - 3000) * 2 // 3,
                            len(text) - 3000,
                        )
                    )
                return text, f"arXiv 正文節錄（{kind.upper()}）與摘要"
    return "", ""
