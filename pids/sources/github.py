"""GitHub repositories and releases. Ordinary pushes never become new releases."""

import json
import logging
import os
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

from pids.schema import DAY, YEAR, Candidate, Source, Topic, now

from .feeds import canonical, compact, references
from .network import SourceError, fetch

log = logging.getLogger(__name__)

SEARCH = "https://api.github.com/search/repositories"
# Young projects are checked again until this age, so one that gains stars later is not missed.
RECHECK = timedelta(days=14)
# Older projects still count as news to the reader, up to YEAR and while they are maintained.
ACTIVE = timedelta(days=30)
RECHECKS = 2  # topics per sync
_REPO_URL = re.compile(r"https://github\.com/([A-Za-z0-9][\w-]{0,38}/[\w.-]{1,100})/?", re.ASCII)


def repo_name(url: str) -> str:
    m = _REPO_URL.fullmatch(url)
    if not m or m.group(1).split("/")[-1] in {".", ".."}:
        raise ValueError("請填寫 GitHub 專案首頁，例如 https://github.com/huggingface/transformers")
    return m.group(1)


_searches: list[float] = []
_turn = threading.Lock()


def _wait(limit: int) -> None:
    """Keep searches within GitHub's quota for any 60 seconds."""
    with _turn:
        _searches[:] = [t for t in _searches if t > time.monotonic() - 61]
        if len(_searches) >= limit:
            time.sleep(max(0, _searches[-limit] + 61 - time.monotonic()))
        _searches.append(time.monotonic())


def _api(url: str):
    token = os.getenv("GITHUB_TOKEN", "")
    if url.startswith(SEARCH):
        _wait(28 if token else 9)
    return json.loads(fetch(url, token=token))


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


def _found(query: str, sort: str = "stars") -> list[dict]:
    params = urlencode({"q": query, "sort": sort, "order": "desc", "per_page": 50})
    response = _api(SEARCH + "?" + params)
    if response.get("incomplete_results"):
        raise SourceError("GitHub 查詢未完成，請縮小關鍵詞範圍或稍後重試")
    return response["items"]


def repositories(
    source: Source, topics: list[Topic], since: datetime, min_stars: int = 0
) -> list[Candidate]:
    """Projects with at least ``min_stars`` stars: new ones, and older ones worth a mention.

    Besides projects created since ``since``, a few topics per sync are searched for young
    projects that reached the threshold later and for maintained projects up to a year old.
    A source query with its own ``stars:`` condition replaces ``min_stars``.
    """
    discovery = source.query == "active"
    date = since.astimezone(UTC).date()
    if discovery:
        queries = [f"pushed:>={date}"]
    elif source.query:
        queries = [source.query]
    else:
        active = sorted((t for t in topics if t.enabled), key=lambda t: t.priority, reverse=True)
        queries = list(dict.fromkeys(terms for t in active if (terms := _terms(t))))[:6]
    if re.search(r"\bstars:", source.query):
        min_stars = 0
    limits = "archived:false is:public" + (f" stars:>={min_stars}" if min_stars else "")
    repos = []
    for query in queries:
        repos += _found(f"{query} created:>={date} {limits}")
    today = now()
    young, oldest = today - RECHECK, today - YEAR
    if min_stars and not discovery and young < since:
        # Take turns, so every topic is checked again several times before a project is too old.
        first = today.toordinal() * RECHECKS
        turns = dict.fromkeys(
            queries[(first + n) % len(queries)] for n in range(RECHECKS) if queries
        )
        border = young.astimezone(UTC).date()
        recent = f"created:{border}..{date - DAY}"
        older = f"created:{oldest.astimezone(UTC).date()}..{border - DAY}"
        older += f" pushed:>={(today - ACTIVE).astimezone(UTC).date()}"
        try:
            for query in turns:
                repos += _found(f"{query} {recent} {limits}")
                # The latest activity differs every day, so busy topics do not repeat themselves.
                repos += _found(f"{query} {older} {limits}", "updated")
        except SourceError as exc:
            log.warning("%s: 較早專案的查詢未完成 (%s)", source.name, exc)
    else:
        oldest = since
    results = {}
    for repo in repos:
        created = datetime.fromisoformat(repo["created_at"])
        if created < oldest or repo.get("private", True) or repo.get("fork"):
            continue
        if repo["stargazers_count"] < min_stars:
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
