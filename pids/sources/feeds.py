"""Official RSS/Atom feeds and the two public HTML indexes without a feed."""

import io
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from itertools import islice
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import feedparser
from bs4 import BeautifulSoup

from pids.schema import Candidate, Source

from .network import SourceError, check_url, fetch

SITES = ("https://www.anthropic.com/news", "https://ai.meta.com/blog/")
FEEDS = {
    "OpenAI": "https://openai.com/news/rss.xml",
    "Google DeepMind": "https://deepmind.google/blog/rss.xml",
    "Microsoft Research": "https://www.microsoft.com/en-us/research/feed/",
    "Hugging Face": "https://huggingface.co/blog/feed.xml",
    "Qwen": "https://qwen.ai/research/rss",
    "Mistral AI": "https://mistral.ai/news/rss",
}
_DATE = re.compile(r"\b[A-Z][a-z]{2,8} \d{1,2}, 20\d{2}\b")
_REFERENCE = re.compile(
    r"https?://(?:www\.)?(?:github\.com/[\w.-]+/[\w.-]+|arxiv\.org/(?:abs|pdf)/[\w./-]+)",
    re.IGNORECASE,
)


def compact(text: str, n: int = 4000) -> str:
    return " ".join(text.split())[:n]


def canonical(url: str) -> str:
    """Drop tracking parameters and fragments, retaining query-based article IDs."""
    try:
        check_url(url, https_only=False)
        p = urlsplit(url)
        query = [
            (k, v)
            for k, v in parse_qsl(p.query, keep_blank_values=True)
            if not k.lower().startswith(("utm_", "fbclid", "gclid"))
        ]
        return urlunsplit((p.scheme, p.netloc.lower(), p.path.rstrip("/"), urlencode(query), ""))
    except ValueError:
        return ""


def references(text: str) -> list[str]:
    links = [canonical(m.group().rstrip(".")) for m in _REFERENCE.finditer(text)]
    return list(dict.fromkeys(link for link in links if link))[:12]


def _published(entry) -> datetime | None:
    stamp = entry.get("published_parsed") or entry.get("updated_parsed")
    if stamp:
        try:
            return datetime(*stamp[:6], tzinfo=UTC)
        except ValueError:
            return None
    return None


def rss(raw: bytes, base: str, since: datetime) -> list[Candidate]:
    # Always pass a file object. Passing an untrusted string to feedparser can open a URL.
    data = feedparser.parse(io.BytesIO(raw))
    if not data.version or (data.bozo and not data.entries):
        raise SourceError("無法解析 RSS 或 Atom，請確認訂閱網址")
    articles = {}
    valid = 0
    for entry in data.entries:
        title = compact(entry.get("title", ""), 500)
        link = entry.get("link") or entry.get("id")
        url = canonical(urljoin(base, link)) if link else ""
        if not title or not url:
            continue
        valid += 1
        published = _published(entry)
        if published and published < since:
            continue
        html = entry.get("summary", "")
        content = " ".join(field.get("value", "") for field in entry.get("content", []))
        excerpt = html or content
        if "<" in excerpt and ">" in excerpt:
            excerpt = BeautifulSoup(excerpt, "html.parser").get_text(" ", strip=True)
        articles.setdefault(
            url,
            Candidate(
                key="url:" + url,
                kind="news",
                title=title,
                url=url,
                published=published,
                excerpt=compact(excerpt),
                links=references(html + " " + content),
                tags=[t.term for t in entry.get("tags", []) if t.get("term")][:20],
            ),
        )
    if data.entries and not valid:
        raise SourceError("訂閱內容缺少可用的標題或原始連結")
    return list(articles.values())


def news(raw: bytes, base: str, since: datetime) -> list[Candidate]:
    page = BeautifulSoup(raw.decode("utf-8", errors="replace"), "html.parser")
    articles = {}
    dates_found = 0
    origin = urlsplit(base)
    sections = {"news", "research", "engineering", "science"} if base == SITES[0] else {"blog"}
    for anchor in page.find_all("a", href=True):
        url = canonical(urljoin(base, anchor["href"]))
        target = urlsplit(url)
        path = target.path.strip("/").split("/")
        if (
            target.netloc != origin.netloc
            or len(path) != 2
            or path[0] not in sections
            or url in articles
        ):
            continue
        heading = anchor.find(["h1", "h2", "h3", "h4"]) or anchor
        title = compact(heading.get_text(" ", strip=True), 500)
        # Anthropic category chips also use /news/{slug} and occur next to stories.
        if base == SITES[0] and heading is anchor and title.casefold().replace(" ", "-") == path[1]:
            continue
        if not title or title in {"FEATURED", "Learn More", "Read More"}:
            continue
        # Both sites change generated CSS classes. Only use a date from the same card.
        for card in islice(anchor.parents, 4):
            dates = set(_DATE.findall(card.get_text(" ", strip=True)))
            if not dates:
                continue
            if len(dates) != 1:
                break
            try:
                date = parsedate_to_datetime(dates.pop() + " 00:00:00 GMT")
            except ValueError:
                break
            dates_found += 1
            if date >= since:
                summary = anchor.find("p")
                articles[url] = Candidate(
                    key="url:" + url,
                    kind="news",
                    title=title,
                    url=url,
                    published=date,
                    excerpt=compact(summary.get_text(" ", strip=True)) if summary else "",
                    meta={"date_precision": "day"},
                )
            break
    if not dates_found:
        raise SourceError("找不到有日期的官方文章，來源頁面可能改版")
    return list(articles.values())


def _enrich(article: Candidate, origin: str) -> None:
    """Additional context is best-effort and restricted to official article URLs."""
    if urlsplit(article.url).netloc != urlsplit(origin).netloc:
        return
    try:
        raw = fetch(article.url, retry=False, timeout=5, limit=3_000_000)
    except SourceError:
        article.meta["detail_unavailable"] = True
        return
    page = BeautifulSoup(raw.decode("utf-8", errors="replace"), "html.parser")
    main = page.find("article") or page.find("main")
    if main:
        for node in main.select("nav, footer, aside"):
            node.decompose()
        links = references(" ".join(x["href"] for x in main.find_all("a", href=True)))
        article.links = list(dict.fromkeys(article.links + links))[:12]
        if not article.excerpt:
            article.excerpt = compact(
                " ".join(p.get_text(" ", strip=True) for p in main.find_all("p"))
            )
    if not article.excerpt:
        description = page.find("meta", attrs={"name": "description"})
        if description:
            article.excerpt = compact(description.get("content", ""))


def official(source: Source, since: datetime) -> list[Candidate]:
    reader = news if source.kind == "news" else rss
    items = reader(fetch(source.url), source.url, since)
    if source.url in SITES or source.url in FEEDS.values():
        recent = sorted(
            (item for item in items if item.published), key=lambda x: x.published, reverse=True
        )
        for item in recent[:3]:
            _enrich(item, source.url)
    return items
