"""Main text of an announcement, shared page or repository README, so summaries have substance.

Feeds often carry one sentence. Requests go through the source boundary: public HTTPS
only, size-limited, no credentials. Failures leave the feed excerpt as the only input.
"""

import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

from .sources.network import SourceError, fetch

LIMIT = 9000
SECONDS = 15


def _extract(kind: str, url: str, limit: int) -> str:
    raw = fetch(url, retry=False, timeout=10, limit=limit)
    # Parsing runs outside the web worker, so a page built to be slow cannot freeze Pulsar.
    result = subprocess.run(
        [sys.executable, "-I", str(Path(__file__).with_name("ai_text.py")), kind],
        input=raw,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=SECONDS,
        check=True,
    )
    return result.stdout.decode("utf-8")


def _page(url: str, loose: bool = False) -> str:
    return _extract("loose" if loose else "page", url, 5_000_000)


def _readme(owner: str, repo: str) -> str:
    url = f"https://raw.githubusercontent.com/{owner}/{repo}/HEAD/README.md"
    return _extract("readme", url, 2_000_000)


def text(item: dict) -> tuple[str, str]:
    """Return text and an honest basis label, or an empty pair if unavailable."""
    if (item.get("meta") or {}).get("network") == "x":
        return "", ""
    parts = urlsplit(str(item.get("url") or ""))
    path = [p for p in parts.path.split("/") if p]
    try:
        if parts.hostname == "github.com" and len(path) == 2:
            body, label = _readme(*path), "專案 README"
        elif item.get("kind") == "news":
            body, label = _page(item["url"]), "公告全文"
        elif item.get("kind") == "discovery":
            # Product pages people share rarely mark their main text.
            body, label = _page(item["url"], loose=True), "原始網頁"
        else:
            return "", ""
    except (SourceError, OSError, subprocess.SubprocessError):
        return "", ""
    return (body[:LIMIT], label) if len(body) >= 200 else ("", "")
