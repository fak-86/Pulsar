"""Opt-in X account references. No post text, profile or media enters the library."""

import json
import os
import re
from datetime import UTC, datetime
from urllib.parse import urlencode, urlsplit

from pids.ranking import hits
from pids.schema import Candidate, Source, Topic

from .feeds import canonical, references
from .network import SourceError, fetch

_API = "https://api.x.com/2/users/"
_PAGE_SIZE = 10
_ID = re.compile(r"[0-9]{1,19}")


def username(url: str) -> str:
    match = re.fullmatch(r"https://x\.com/([a-zA-Z0-9_]{1,20})/?", url)
    if not match:
        raise ValueError("請填公開帳號首頁，例如 https://x.com/XDevelopers")
    return match.group(1)


def _get(path: str, params: dict, token: str) -> dict:
    # These reads are metered. Never retry a failed request or follow pagination.
    raw = fetch(_API + path + "?" + urlencode(params), token=token, limit=1_000_000, retry=False)
    data = json.loads(raw)
    if data.get("errors"):
        raise SourceError("X API 回報查詢錯誤，請確認帳號、公開狀態及應用程式權限")
    return data


def _links(post: dict) -> list[str]:
    links = []
    for entity in post.get("entities", {}).get("urls", []):
        if entity.get("media_key"):
            continue
        target = entity.get("unwound_url") or entity.get("expanded_url") or entity.get("url")
        url = canonical(target or "")
        if url and urlsplit(url).hostname not in {"t.co", "pic.twitter.com"}:
            links.append(url)
    links.extend(references(post.get("text", "")))
    for ref in post.get("referenced_posts", []):
        if (
            ref.get("type") == "quoted"
            and _ID.fullmatch(ref["id"])
            and not any(
                urlsplit(link).hostname in {"x.com", "twitter.com"}
                and urlsplit(link).path.endswith("/status/" + ref["id"])
                for link in links
            )
        ):
            links.append("https://x.com/i/status/" + ref["id"])
    return list(dict.fromkeys(links))[:12]


def _tags(post: dict, topics: list[Topic], links: list[str]) -> list[str]:
    # Local matching leaves only the reader's own search terms in the index.
    text = " ".join([post.get("text", ""), *links]).casefold()
    words = []
    for topic in topics:
        if topic.enabled:
            words.extend(
                hits(
                    text,
                    [
                        *topic.keywords,
                        *topic.related,
                        *topic.preferences,
                        *topic.required,
                        *topic.exclude,
                    ],
                )
            )
    return list(dict.fromkeys(words))[:80]


def _title(handle: str, links: list[str]) -> str:
    title = f"@{handle} 在 X 分享"
    if not links:
        return title
    target = urlsplit(links[0])
    short = target.hostname
    if short in {"github.com", "arxiv.org", "huggingface.co"}:
        short += "/" + "/".join(target.path.strip("/").split("/")[:2])
    return f"{title} · {short[:120]}"


def posts(source: Source, topics: list[Topic], since: datetime) -> list[Candidate]:
    handle = username(source.url)
    if not source.enabled:
        raise SourceError("X 帳號已暫停，啟用後才會進行付費查詢")
    token = os.getenv("X_BEARER_TOKEN", "").strip()
    if not token:
        raise SourceError("尚未設定 X_BEARER_TOKEN，未發出付費查詢")
    lookup = _get("by/username/" + handle, {"user.fields": "protected,withheld"}, token)
    user = lookup.get("data") or {}
    if user.get("protected") is not False or user.get("withheld"):
        raise SourceError("無法確認此 X 帳號公開可用，已停止讀取貼文")
    author = user.get("id", "")
    if not _ID.fullmatch(author) or user.get("username", "").casefold() != handle.casefold():
        raise SourceError("X 帳號識別碼或名稱無法確認")
    params = {
        "start_time": since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "max_results": _PAGE_SIZE,
        "exclude": "replies,retweets",
        "post.fields": "author_id,created_at,entities,referenced_posts,possibly_sensitive,withheld",
    }
    page = _get(author + "/tweets", params, token)
    if "data" not in page and page.get("meta", {}).get("result_count") != 0:
        raise SourceError("X API 未提供有效貼文列表，請確認讀取權限")
    results = {}
    for post in page.get("data", [])[:_PAGE_SIZE]:
        if post.get("withheld") or post.get("possibly_sensitive"):
            continue
        if any(
            ref["type"] in {"replied_to", "retweeted"} for ref in post.get("referenced_posts", [])
        ):
            continue
        post_id = post["id"]
        if post.get("author_id") != author or not _ID.fullmatch(post_id):
            raise SourceError("無法確認 X 貼文的來源帳號或識別碼")
        created = datetime.fromisoformat(post["created_at"])
        if created < since:
            continue
        links = _links(post)
        results[post_id] = Candidate(
            key="x:" + post_id,
            kind="discovery",
            event_type="shared",
            url=f"https://x.com/{handle}/status/{post_id}",
            published=created,
            title=_title(handle, links),
            links=links,
            tags=_tags(post, topics, links),
            excerpt="X 社群線索。日期是分享時間，請回到原始來源確認發布日、成果與限制。",
            meta={"network": "x", "post_id": post_id, "username": handle, "author_id": author},
        )
    return list(results.values())
