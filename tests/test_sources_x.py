"""Use only synthetic, in-process responses. Never contact a metered API in tests."""

import json
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from pids.schema import Source, Topic
from pids.sources import SourceError, collect, defaults, network, validate_source, x

SINCE = datetime(2026, 4, 2, tzinfo=UTC)
ACCOUNT = Source(name="X reading", kind="x", url="https://x.com/Example_12", enabled=True)
USER = {"id": "123", "username": "example_12", "protected": False}
POST = {
    "author_id": "123",
    "id": "456",
    "created_at": "2026-04-02T00:00:00Z",
    "text": "Synthetic private fixture text about AI Agent",
    "entities": {
        "urls": [
            {"expanded_url": "https://github.com/demo/agent?utm_medium=timeline"},
            {"unwound_url": "https://arxiv.org/abs/2604.00123v1"},
            {"url": "https://t.co/unresolved"},
            {"url": "https://127.0.0.1/"},
            {"url": "javascript:alert(0)"},
        ]
    },
    "referenced_posts": [{"type": "quoted", "id": "890"}],
}


@pytest.fixture(autouse=True)
def no_paid_calls(monkeypatch):
    def forbid(*args, **kwargs):
        pytest.fail("Unexpected live network call")

    monkeypatch.setattr(network, "_public_ip", forbid)
    monkeypatch.setenv("X_BEARER_TOKEN", "synthetic")


@pytest.mark.parametrize(
    "url",
    [
        "https://x.com/@name",
        "https://x.com/name/status/999",
        "https://x.com/name?foo=bar",
        "https://x.com.evil.org/name",
        "https://x.com/name%2Fother",
        "https://x.com/" + "a" * 21,
    ],
)
def test_only_account_homepages(url):
    with pytest.raises(ValueError):
        validate_source(ACCOUNT.model_copy(update={"url": url}))


def test_no_default_no_token_or_paused(monkeypatch):
    assert not any(src.kind == "x" for src in defaults())
    with pytest.raises(ValueError):
        validate_source(ACCOUNT.model_copy(update={"query": "anything"}))
    with pytest.raises(SourceError, match="暫停"):
        collect(ACCOUNT.model_copy(update={"enabled": False}), [], SINCE)
    monkeypatch.delenv("X_BEARER_TOKEN")
    with pytest.raises(SourceError, match="X_BEARER_TOKEN"):
        collect(ACCOUNT, [], SINCE)


def test_read_only_public_references_no_text_or_remote_keywords(monkeypatch):
    seen = []

    def stub(url, **kwargs):
        seen.append(url)
        assert kwargs == {"token": "synthetic", "retry": False, "limit": 1_000_000}
        assert "AI" not in url and "synthetic" not in url
        if len(seen) == 1:
            assert url.startswith("https://api.x.com/2/users/by/username/Example_12?")
            return json.dumps({"data": USER})
        assert url.startswith("https://api.x.com/2/users/123/tweets?")
        params = parse_qs(urlsplit(url).query)
        assert params["max_results"] == ["10"] and params["exclude"] == ["replies,retweets"]
        assert "created_at" in params["post.fields"][0] and params["start_time"] == [
            "2026-04-02T00:00:00Z"
        ]
        return json.dumps(
            {
                "data": [
                    POST,
                    POST,
                    dict(POST, id="999", created_at="2026-04-01T23:59:59Z"),
                    dict(POST, id="998", withheld={"country_codes": ["US"]}),
                    dict(POST, id="997", possibly_sensitive=True),
                    dict(POST, id="996", referenced_posts=[{"type": "retweeted"}]),
                ],
                "meta": {"next_token": "do-not-fetch"},
            }
        )

    monkeypatch.setattr(x, "fetch", stub)
    topic = Topic(name="agent", keywords=["AI Agent", "MCP"])
    (item,) = collect(ACCOUNT, [topic], SINCE)
    assert len(seen) == 2
    assert item.url == "https://x.com/Example_12/status/456" and item.key == "x:456"
    assert item.kind == "discovery" and item.event_type == "shared"
    assert item.published == SINCE and item.tags == ["AI Agent"]
    assert item.meta["network"] == "x" and item.meta["author_id"] == "123"
    assert "fixture" not in item.model_dump_json()
    assert item.links == [
        "https://github.com/demo/agent",
        "https://arxiv.org/abs/2604.00123v1",
        "https://x.com/i/status/890",
    ]


@pytest.mark.parametrize(
    "profile",
    [
        {"data": dict(USER, protected=True)},
        {"data": dict(USER, username="other")},
        {"data": dict(USER, withheld={"scope": "user"})},
        {"data": {"id": "123"}},
        {"errors": [{"message": "do not expose provider details"}]},
    ],
)
def test_profile_failure_prevents_second_request(monkeypatch, profile):
    responses = iter([profile])
    monkeypatch.setattr(x, "fetch", lambda *a, **kw: json.dumps(next(responses)))
    with pytest.raises(SourceError) as exc:
        collect(ACCOUNT, [], SINCE)
    assert "provider details" not in str(exc.value)


def test_empty_timeline(monkeypatch):
    responses = iter([{"data": USER}, {"meta": {"result_count": 0}}])
    monkeypatch.setattr(x, "fetch", lambda *a, **kw: json.dumps(next(responses)))
    assert collect(ACCOUNT, [], SINCE) == []


@pytest.mark.parametrize(("status", "match"), [(302, "重新導向"), (402, "點數"), (503, "503")])
def test_no_paid_redirects_or_retries(monkeypatch, status, match):
    seen = []
    monkeypatch.setattr(network, "_public_ip", lambda host: "1.1.1.1")

    def respond(self, request):
        seen.append(request)
        assert request.headers["host"] == "api.x.com"
        assert request.headers["Authorization"] == "Bearer synthetic"
        return httpx.Response(status, headers={"Location": "https://api.github.com/redirect"})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    with pytest.raises(SourceError, match=match):
        collect(ACCOUNT, [], SINCE)
    assert len(seen) == 1
