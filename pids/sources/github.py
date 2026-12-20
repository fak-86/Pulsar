"""GitHub repositories and releases. Ordinary pushes never become new releases."""

import json
import os
import re
from datetime import UTC, datetime
from urllib.parse import urlencode

from pids.schema import Candidate, Source, Topic

from .feeds import canonical, compact, references
from .network import SourceError, fetch

SEARCH = "https://api.github.com/search/repositories"
_REPO_URL = re.compile(r"https://github\.com/([A-Za-z0-9][\w-]{0,38}/[\w.-]{1,100})/?", re.ASCII)


def repo_name(url: str) -> str:
    m = _REPO_URL.fullmatch(url)
    if not m or m.group(1).split("/")[-1] in {".", ".."}:
        raise ValueError("請填寫 GitHub 專案首頁，例如 https://github.com/huggingface/transformers")
    return m.group(1)


def _api(url: str):
    return json.loads(fetch(url, token=os.getenv("GITHUB_TOKEN", "")))


def _metadata(repo: dict) -> dict:
    if repo.get("private", True):
        raise SourceError("只支援公開 GitHub 專案")
    license_id = (repo.get("license") or {}).get("spdx_id")
    return {
        "repo_url": "https://github.com/" + repo["full_name"],
        "license": "" if license_id in {None, "NOASSERTION"} else license_id,
        "language": repo.get("language") or "",
        "first_published": repo["created_at"],
        "stars": repo["stargazers_count"],
    }


def releases(source: Source, since: datetime) -> list[Candidate]:
    base = "https://api.github.com/repos/" + repo_name(source.url)
    repo = _api(base)
    meta = _metadata(repo)
    results = []
    for release in _api(base + "/releases?per_page=30"):
        if release.get("draft") or not release.get("published_at"):
            continue
        date = datetime.fromisoformat(release["published_at"])
        url = canonical(release["html_url"])
        if date < since or not url:
            continue
        body = release.get("body") or ""
        version = compact(release["tag_name"], 160)
        results.append(
            Candidate(
                key=f"github:{repo['id']}",
                kind="repo",
                version=version,
                published=date,
                title=repo["full_name"] + " · " + compact(release.get("name") or version, 250),
                url=url,
                event_type="release",
                tags=repo.get("topics", []),
                links=[meta["repo_url"], *references(body)],
                excerpt=compact(body),
                meta={**meta, "prerelease": bool(release.get("prerelease"))},
            )
        )
    return results


def _terms(topic: Topic) -> str:
    # Only configured search words are sent to GitHub. Never include descriptions/notes.
    terms = []
    for word in topic.keywords:
        cleaned = compact(re.sub(r'[":\\]', " ", word), 45)
        if cleaned:
            terms.append('"' + cleaned + '"')
        if len(terms) == 4:
            break
    return " OR ".join(terms)


def repositories(source: Source, topics: list[Topic], since: datetime) -> list[Candidate]:
    discovery = source.query == "active"
    date = since.astimezone(UTC).date()
    if discovery:
        queries = [f"pushed:>={date}"]
    elif source.query:
        queries = [source.query]
    else:
        active = sorted((t for t in topics if t.enabled), key=lambda t: t.priority, reverse=True)
        queries = list(dict.fromkeys(terms for t in active if (terms := _terms(t))))[:6]
    results = {}
    for query in queries:
        params = urlencode(
            {
                "q": f"{query} created:>={date} archived:false is:public",
                "sort": "stars",
                "order": "desc",
                "per_page": 50,
            }
        )
        response = _api(SEARCH + "?" + params)
        if response.get("incomplete_results"):
            raise SourceError("GitHub 查詢未完成，請縮小關鍵詞範圍或稍後重試")
        for repo in response["items"]:
            created = datetime.fromisoformat(repo["created_at"])
            if created < since or repo.get("private", True) or repo.get("fork"):
                continue
            found = candidate(repo, discovery)
            results[found.key] = found
    return list(results.values())


def candidate(repo: dict, discovery: bool = False) -> Candidate:
    meta = _metadata(repo)
    excerpt = compact(repo.get("description") or "")
    return Candidate(
        key=f"github:{repo['id']}",
        kind="repo",
        title=repo["full_name"],
        url=meta["repo_url"],
        published=datetime.fromisoformat(repo["created_at"]),
        event_type="created",
        tags=repo.get("topics", []),
        links=references(excerpt),
        excerpt=excerpt,
        meta={**meta, "discovery": discovery},
    )
