"""Targeted keyword searches for follow-up terms the user explicitly queued. Read-only.

Only the queued term itself is sent, to GitHub, arXiv and Hacker News. Feeds, official
news pages and X cannot be searched by keyword, so those rely on regular collection.
"""

import json
import re
from datetime import datetime
from urllib.parse import urlencode

from pids.schema import Candidate

from . import arxiv, feeds, github
from .network import fetch

HN = "https://hn.algolia.com/api/v1/search"
LIMIT = 20
FALLBACK = 3


def clean(term: str) -> str:
    return feeds.compact(re.sub(r'[":\\()]', " ", term), 100).strip()


def _github(term: str) -> list[Candidate]:
    params = urlencode(
        {
            "q": f'"{term}" archived:false is:public',
            "sort": "stars",
            "order": "desc",
            "per_page": LIMIT,
        }
    )
    response = github._api(github.SEARCH + "?" + params)
    return [
        github.candidate(repo)
        for repo in response["items"]
        if not repo.get("private", True) and not repo.get("fork")
    ]


def _arxiv(term: str) -> list[Candidate]:
    params = urlencode(
        {
            "search_query": f'all:"{term}"',
            "sortBy": "relevance",
            "sortOrder": "descending",
            "start": 0,
            "max_results": LIMIT,
        }
    )
    return arxiv._parse(arxiv._page(arxiv.ENDPOINT + "?" + params))[0]


def _hn(term: str) -> list[Candidate]:
    params = urlencode({"query": term, "tags": "story", "hitsPerPage": LIMIT})
    data = json.loads(fetch(HN + "?" + params))
    results = []
    for hit in data["hits"]:
        thread = "https://news.ycombinator.com/item?id=" + str(int(hit["objectID"]))
        url = feeds.canonical(hit.get("url") or "") or thread
        if not hit.get("title"):
            continue
        results.append(
            Candidate(
                key="url:" + url,
                kind="discovery",
                title=feeds.compact(hit["title"], 500),
                url=url,
                published=datetime.fromisoformat(hit["created_at"]),
                event_type="shared",
                links=[thread],
                excerpt="Hacker News 討論，由補搜找到。",
                meta={"votes": hit.get("points") or 0},
            )
        )
    return results


def notable(candidates: list[Candidate], min_stars: int) -> list[Candidate]:
    """Apply the star threshold, but never leave a queued term without its best projects.

    When no project reaches the threshold, the FALLBACK most starred ones are kept.
    """
    repos = [c for c in candidates if c.kind == "repo"]
    kept = [c for c in repos if c.meta["stars"] >= min_stars]
    if not kept:
        kept = sorted(repos, key=lambda c: c.meta["stars"], reverse=True)[:FALLBACK]
    keys = {c.key for c in kept}
    return [c for c in candidates if c.kind != "repo" or c.key in keys]


SEARCHES = {"GitHub": _github, "arXiv": _arxiv, "Hacker News": _hn}


def search(term: str) -> tuple[list[Candidate], list[str]]:
    """Return candidates from every searchable source and the names of sources that failed."""
    term = clean(term)
    if not term:
        return [], []
    found, failed = [], []
    for name, run in SEARCHES.items():
        try:
            found.extend(run(term))
        except Exception:  # noqa: BLE001 - isolate each source
            failed.append(name)
    return found, failed
