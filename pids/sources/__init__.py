"""Public synchronous adapter boundary. All network operations are read-only."""

import json
from datetime import datetime
from urllib.parse import urlencode
from xml.etree.ElementTree import ParseError

from pids.schema import Candidate, Source, Topic

from . import arxiv, feeds, github, x
from .network import SourceError, check_url, fetch

HN = "https://hn.algolia.com/api/v1/search"


def defaults() -> list[Source]:
    return [
        *(Source(name=name, kind="rss", url=url) for name, url in feeds.FEEDS.items()),
        Source(name="Anthropic", kind="news", url=feeds.SITES[0]),
        Source(name="Meta AI", kind="news", url=feeds.SITES[1]),
        Source(name="arXiv", kind="arxiv", url=arxiv.ENDPOINT, query=arxiv.DEFAULT_CATEGORIES),
        Source(name="GitHub Search", kind="github", url=github.SEARCH),
        Source(
            name="GitHub Releases · Transformers",
            kind="releases",
            url="https://github.com/huggingface/transformers",
        ),
        Source(name="Hacker News · Show HN", kind="hn", url=HN),
        Source(name="GitHub · 近期熱門", kind="github", url=github.SEARCH, query="active"),
    ]


def validate_source(source: Source) -> None:
    check_url(source.url)
    fixed = {"arxiv": arxiv.ENDPOINT, "github": github.SEARCH, "hn": HN}
    if source.kind in fixed and source.url != fixed[source.kind]:
        raise ValueError(f"此來源的 API 網址應為 {fixed[source.kind]}")
    if source.kind == "news" and source.url not in feeds.SITES:
        raise ValueError("僅支援內建的官方新聞頁，自訂來源請使用 RSS 或 Atom")
    if source.kind == "arxiv":
        arxiv.categories(source.query)
    if source.kind == "releases":
        github.repo_name(source.url)
    if source.kind == "x":
        x.username(source.url)
    if source.kind == "github" and len(source.query) > 200:
        raise ValueError("GitHub 搜尋條件不得超過 200 字元")
    if source.kind not in {"github", "arxiv", "hn"} and source.query:
        raise ValueError("此來源類型不接受搜尋條件")


def _show_hn(source: Source, since: datetime) -> list[Candidate]:
    params = urlencode(
        {
            "tags": "show_hn",
            "numericFilters": f"created_at_i>={int(since.timestamp())}",
            "hitsPerPage": 50,
            "query": source.query,
        }
    )
    data = json.loads(fetch(HN + "?" + params))
    results = []
    for hit in data["hits"]:
        url = feeds.canonical(hit.get("url") or "")
        date = datetime.fromisoformat(hit["created_at"])
        if not url or not hit.get("title") or date < since:
            continue
        results.append(
            Candidate(
                key="url:" + url,
                kind="discovery",
                title=feeds.compact(hit["title"], 500),
                url=url,
                published=date,
                event_type="shared",
                links=["https://news.ycombinator.com/item?id=" + str(int(hit["objectID"]))],
                excerpt="Show HN 分享時間，專案首次發布日期尚未確認。",
                meta={"votes": hit.get("points") or 0},
            )
        )
    return results


def collect(
    source: Source, topics: list[Topic], since: datetime, min_stars: int = 0
) -> list[Candidate]:
    """Collect at or after an aware UTC/local instant; callers decide upper cutoff.

    ``min_stars`` applies to GitHub searches only, not to releases of a project the user follows.
    """
    validate_source(source)
    if since.utcoffset() is None:
        raise ValueError("蒐集時間必須包含時區")
    try:
        match source.kind:
            case "rss" | "news":
                return feeds.official(source, since)
            case "arxiv":
                return arxiv.papers(source, since)
            case "github":
                return github.repositories(source, topics, since, min_stars)
            case "releases":
                return github.releases(source, since)
            case "hn":
                return _show_hn(source, since)
            case "x":
                return x.posts(source, topics, since)
    except (ParseError, ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError):
        raise SourceError("來源內容格式異常，請檢查網站是否改版") from None
    raise SourceError("未知來源類型")
