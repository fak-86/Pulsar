"""No public network required. Exercise external contracts through their wire formats."""

import gzip
import json
import socket
import time
import zlib
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from pids import sources
from pids.schema import Source, Topic
from pids.sources import SourceError, arxiv, feeds, github, network

SINCE = datetime(2026, 1, 1, tzinfo=UTC)
REPO = {
    "id": 72,
    "full_name": "demo/app",
    "private": False,
    "created_at": "2026-01-01T00:00:00Z",
    "stargazers_count": 78,
    "license": {"spdx_id": "MIT"},
    "language": "Python",
}


def by_kind(kind):
    return next(s for s in sources.defaults() if s.kind == kind)


def test_every_source_is_ready_and_independent():
    src = sources.defaults()
    assert len(src) == 13
    for s in src:
        sources.validate_source(s)
    assert len({s.name for s in src}) == len(src)
    assert set(arxiv.categories(by_kind("arxiv").query)) == {
        "cs.AI",
        "cs.CV",
        "cs.CL",
        "cs.LG",
        "eess.AS",
        "cs.RO",
    }


@pytest.mark.parametrize(
    ("kind", "url"),
    [
        ("rss", "http://example.com"),
        ("rss", "https://localhost"),
        ("rss", "https://[::1]/rss"),
        ("rss", "https://127.0.0.1/rss"),
        ("rss", "https://example.com:8989"),
        ("rss", "https://user@example.com/feed"),
        ("rss", "https://[::ffff:127.0.0.1]"),
        ("news", "https://example.com"),
        ("github", "https://example.com"),
        ("releases", "https://github.com/x/y/refs"),
        ("releases", "https://github.com/user/.."),
        ("arxiv", "https://example.com"),
    ],
)
def test_disallowed_source(kind, url):
    with pytest.raises(ValueError):
        sources.validate_source(Source(name="test", kind=kind, url=url))


def test_mixed_dns_blocked(monkeypatch):
    def resolve(*args, **kwargs):
        return [(0, 0, 0, "", (ip, 443)) for ip in ["1.1.1.1", "10.0.0.1"]]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    with pytest.raises(SourceError, match="非公開"):
        network.fetch("https://example.com/feed")


def test_pin_ip_check_redirect_and_scope_auth(monkeypatch):
    requests = []
    monkeypatch.setattr(network, "_public_ip", lambda host: "1.1.1.1")

    def respond(self, request):
        requests.append(request)
        redirect = "https://example.com/redirect" if len(requests) == 1 else "https://127.0.0.1/rss"
        return httpx.Response(302, headers={"Location": redirect})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    with pytest.raises(SourceError, match="重新導向"):
        network.fetch("https://api.github.com/anything", token="mock-token")
    first, second = requests
    assert first.url.host == "1.1.1.1"
    assert first.headers["host"] == first.extensions["sni_hostname"] == "api.github.com"
    assert first.headers["authorization"] == "Bearer mock-token"
    assert "authorization" not in second.headers


def test_bounded_retry_and_read(monkeypatch):
    attempts = []
    monkeypatch.setattr(network, "_public_ip", lambda host: "1.1.1.1")
    monkeypatch.setattr(network.time, "sleep", lambda seconds: None)

    def respond(self, request):
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(502)
        return httpx.Response(200, stream=httpx.ByteStream(b"x" * 101))

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    with pytest.raises(SourceError, match="容量"):
        network.fetch("https://example.org", limit=100)
    assert len(attempts) == 2


@pytest.mark.parametrize(
    ("encoding", "pack"), [("gzip", gzip.compress), ("deflate", zlib.compress)]
)
def test_compressed_feeds_are_bounded(encoding, pack):
    def read(raw):
        response = httpx.Response(
            200, headers={"Content-Encoding": encoding}, stream=httpx.ByteStream(raw)
        )
        return network._read(response, 1_000, time.monotonic() + 3)

    text = b"news" * 250
    assert read(pack(text)) == text
    with pytest.raises(SourceError, match="容量"):
        read(pack(text * 100))
    with pytest.raises(SourceError, match="不完整"):
        read(pack(text)[:-4])


def test_rss_date_metadata_and_explicit_refs(monkeypatch):
    raw = b"""<rss version="2.0"><channel>
    <item><title>News</title><link>https://blog.org/ai/?id=12&amp;utm_source=weekly#post</link>
    <pubDate>Thu, 01 Jan 2026 08:00:00 +0800</pubDate><category>AI</category>
    <description><![CDATA[<p>News <a href="https://github.com/a/b/">Code</a></p>
    <p>https://arxiv.org/abs/2501.12345v2.</p>]]></description></item>
    <item><title>Unknown date</title><link>https://blog.org/other</link></item>
    <item><title>Old</title><link>https://blog.org/old</link>
    <pubDate>Wed, 31 Dec 2025 23:59:59 GMT</pubDate></item>
    <item><title>Duplicate</title><link>https://blog.org/ai?id=12</link></item>
    <item><title>Unsafe</title><link>javascript:alert(1)</link></item>
    </channel></rss>"""
    monkeypatch.setattr(feeds, "fetch", lambda url: raw)
    source = Source(kind="rss", url="https://blog.org/rss", name="Blog")
    article, undated = sources.collect(source, [], SINCE)
    assert article.published == SINCE and not undated.published
    assert article.tags == ["AI"] and article.key == "url:https://blog.org/ai?id=12"
    assert article.links == ["https://github.com/a/b", "https://arxiv.org/abs/2501.12345v2"]
    assert "<p>" not in article.excerpt


def test_changed_formats_are_visible():
    with pytest.raises(SourceError, match="RSS"):
        feeds.rss(b"<html>offline</html>", "https://blog.org", SINCE)
    with pytest.raises(SourceError, match="改版"):
        feeds.news(b"<html>article removed</html>", feeds.SITES[1], SINCE)


def test_html_official_listing_and_enrichment(monkeypatch):
    source = by_kind("news")
    raw = b"""<article><time>Jul 4, 2026</time>
      <a href="/news/security">Security</a>
      <a href="/research/sample"><h3>Research topic</h3><p>Abstract</p></a>
    </article>"""
    body = b'<main><a href="https://arxiv.org/abs/2607.12345">paper</a></main>'
    monkeypatch.setattr(feeds, "fetch", lambda url, **kwargs: raw if url == source.url else body)
    (article,) = sources.collect(source, [], SINCE)
    assert article.meta["date_precision"] == "day"
    assert article.title == "Research topic" and article.excerpt == "Abstract"
    assert article.links == ["https://arxiv.org/abs/2607.12345"]
    assert feeds.news(raw, source.url, datetime(2026, 7, 5, tzinfo=UTC)) == []


@pytest.mark.parametrize("query", [None, "", "cs.CV,cs.LG"])
def test_arxiv_physical_ai_query(monkeypatch, query):
    source = by_kind("arxiv")
    if query is not None:
        source.query = query

    def api(url):
        sent = parse_qs(urlsplit(url).query)["search_query"][0]
        if query:
            assert sent == "cat:cs.CV OR cat:cs.LG"
        else:
            assert sent.split(" OR ").count("cat:cs.RO") == 1
        return b"""<feed xmlns="http://www.w3.org/2005/Atom"
            xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">
            <opensearch:totalResults>0</opensearch:totalResults></feed>"""

    monkeypatch.setattr(arxiv, "_page", api)
    assert sources.collect(source, [], SINCE) == []


def test_arxiv_paging_version_and_original_authors(monkeypatch):
    seen = []

    def api(url):
        params = parse_qs(urlsplit(url).query)
        start = int(params["start"][0])
        seen.append(start)
        modified = "2026-01-02" if not start else "2025-12-31"
        return f"""<feed xmlns="http://www.w3.org/2005/Atom"
            xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">
            <opensearch:totalResults>42</opensearch:totalResults>
            <entry><title>New work</title><id>https://arxiv.org/abs/2512.01234v2</id>
            <published>2025-12-30T03:00:00Z</published><updated>{modified}T03:00:00Z</updated>
            <category term="cs.CV"/><author><name>Ada</name></author>
            <summary>Code: https://github.com/demo/app</summary></entry></feed>""".encode()

    monkeypatch.setattr(arxiv, "_page", api)
    (paper,) = sources.collect(by_kind("arxiv"), [], SINCE)
    assert seen == [0, 1]
    assert paper.version == "v2" and paper.key == "arxiv:2512.01234"
    assert paper.published.day == 2 and paper.event_type == "revision"
    assert paper.meta["first_published"].startswith("2025-12-30")
    assert paper.meta["authors"] == ["Ada"] and paper.tags == ["cs.CV"]
    assert paper.links == ["https://github.com/demo/app"]


def test_repo_and_release_same_identity_distinct_dates(monkeypatch):
    queries = []

    def api(url):
        if url.startswith(github.SEARCH):
            queries.append(parse_qs(urlsplit(url).query)["q"][0])
            return {"items": [REPO, dict(REPO, private=True, id=73)]}
        if "/releases?" in url:
            release = {
                "tag_name": "v3",
                "html_url": "https://github.com/demo/app/releases/tag/v3",
                "published_at": "2026-06-01T00:00:00Z",
                "body": "Updates",
            }
            return [release, dict(release, draft=True)]
        return REPO

    monkeypatch.setattr(github, "_api", api)
    topics = [
        Topic(name="x", keywords=["agent"], description="hidden"),
        Topic(name="y", keywords=["private"], enabled=False),
    ]
    (new,) = sources.collect(by_kind("github"), topics, SINCE)
    (release,) = sources.collect(by_kind("releases"), [], SINCE)
    (active,) = sources.collect(by_kind("github").model_copy(update={"query": "active"}), [], SINCE)
    assert len(queries) == 2 and "agent" in queries[0] and "hidden" not in queries[0]
    assert new.key == release.key == active.key == "github:72"
    assert release.published > new.published and release.version == "v3"
    assert release.event_type == "release" and new.event_type == "created"
    assert release.meta["license"] == "MIT" and active.meta["discovery"]


def test_hn_keeps_both_links_and_labels_share_date(monkeypatch):
    hit = {
        "title": "Tool",
        "url": "https://tool.org/",
        "objectID": "42",
        "created_at": "2026-01-01T00:00:00Z",
        "points": 50,
    }
    monkeypatch.setattr(
        sources, "fetch", lambda url: json.dumps({"hits": [hit, dict(hit, url=None)]})
    )
    (item,) = sources.collect(by_kind("hn"), [], SINCE)
    assert item.event_type == "shared" and item.url == "https://tool.org"
    assert item.links == ["https://news.ycombinator.com/item?id=42"] and item.meta["votes"] == 50
