"""No live credentials, network, model, or paid calls are required for this suite."""

import json
import re
import sqlite3
from contextlib import closing

import httpx
import pytest

from pids import ai, ai_fulltext, credentials
from pids.schema import Settings


@pytest.fixture
def db():
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
        conn.row_factory = sqlite3.Row
        conn.executescript(ai.SCHEMA)
        yield conn


@pytest.fixture
def server(monkeypatch):
    requests = []
    replies = []

    def handle(_self, request):
        requests.append(request)
        response = replies.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setenv("CUSTOM_API_BASE_URL", "https://inference.example/v1")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    for provider in ("OPENAI", "ANTHROPIC", "CUSTOM", "GEMINI", "NVIDIA"):
        monkeypatch.setenv(f"{provider}_API_KEY", "test_key")
    return requests, replies


PAPER = {
    "kind": "paper",
    "key": "arxiv:2505.99999",
    "version": "v2",
    "title": "Object Tracking",
    "excerpt": "We present an approach to volleyball tracking.",
    "feedback": {"note": "private-note"},
    "reason": "private-reason",
    "topics": ["private-topic"],
    "meta": {"category": "cs.CV", "secret": "private-record"},
    "url": "https://arxiv.org/abs/2505.99999v2?secret=private-url",
}
LEGACY = {
    "ai_provider": "openai",
    "ai_model": "example",
    "fulltext": False,
    "monthly_budget_usd": 1,
    "input_usd_per_million": 3,
    "output_usd_per_million": 8,
}


def cfg(**changes):
    """Settings saved before source cards, migrated the same way the app loads them."""
    return Settings(**{**LEGACY, **changes}).model_dump()


SETTINGS = cfg()
PROJECTS = [
    {"name": "private-name", "description": "private-description"},
    {"name": "public-name", "description": "public-description", "share_cloud": True},
]
VALID = json.dumps({key: "以 YOLOv8 偵測球員。" for key in ai.Brief.model_fields})


def chat(text=VALID):
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": text}}],
            "usage": {"prompt_tokens": 300, "completion_tokens": 100},
        },
    )


@pytest.mark.parametrize("provider", ["disabled", "mock"])
def test_no_outbound_traffic(provider, db, server):
    result = ai.summarize(PAPER, cfg(ai_provider=provider), PROJECTS, db)
    assert PAPER["excerpt"] not in result["summary"]
    assert re.search("[一-鿿]", result["summary"])
    assert not server[0] and not ai.usage(db)["calls"]
    assert ("模擬" in result["summary"]) == (provider == "mock")


@pytest.mark.parametrize(
    ("field", "prose"),
    [
        ("summary", "The tool improves player tracking."),
        ("problem", "Industrial AI"),
        ("method", "偵測球員。We track each player."),
        ("claim", "研究發現 This method is more accurate."),
        ("evidence", "資料顯示 the model successfully identifies every single player."),
        ("capability", "It works.其他未確認。"),
        ("limits", "テストは未確認です。"),
        ("application", "N/A"),
    ],
)
def test_non_chinese_prose_falls_back_without_rebilling_or_cache(field, prose, db, server):
    requests, replies = server
    replies.append(chat(json.dumps({**json.loads(VALID), field: prose})))
    result = ai.summarize(PAPER, SETTINGS, [], db)
    assert "繁體中文" in result["error"]
    assert not result["details"]
    assert prose not in result["summary"] and PAPER["excerpt"] not in result["summary"]
    assert re.search("[一-鿿]", result["summary"])
    assert len(requests) == 1 and ai.usage(db)["calls"] == 1
    assert db.execute("SELECT count(*) FROM ai_cache").fetchone()[0] == 0


def test_traditional_chinese_conversion_preserves_technical_terms(db, server):
    requests, replies = server
    replies.append(
        chat(
            json.dumps(
                {
                    **json.loads(VALID),
                    "summary": "该模型支持 OpenAI Chat Completions API，减少延迟。",
                    "method": "使用 Model Context Protocol 连接工具。",
                    "limits": "需要 NVIDIA RTX 4080 SUPER，其他条件尚未确认。",
                }
            )
        )
    )
    result = ai.summarize(PAPER, SETTINGS, [], db)
    assert result["summary"].startswith("該模型")
    assert "OpenAI Chat Completions API" in result["summary"]
    assert "Model Context Protocol" in result["details"]["核心方法"]
    assert "NVIDIA RTX 4080 SUPER" in result["details"]["限制"]
    assert "尚未確認" in result["details"]["限制"]
    assert ai.summarize(PAPER, SETTINGS, [], db) == result
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("provider", "host"),
    [
        ("openai", "api.openai.com"),
        ("custom", "inference.example"),
        ("gemini", "generativelanguage.googleapis.com"),
        ("nvidia", "integrate.api.nvidia.com"),
        ("anthropic", "api.anthropic.com"),
    ],
)
def test_cloud_protocol_privacy_pricing_and_cache(provider, host, db, server):
    requests, replies = server
    anthropic = provider == "anthropic"
    replies.append(
        httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": VALID}],
                "usage": {"input_tokens": 300, "output_tokens": 100},
            },
        )
        if anthropic
        else chat()
    )
    settings = cfg(ai_provider=provider)
    brief = ai.summarize(PAPER, settings, PROJECTS, db)
    assert brief["summary"] == "以 YOLOv8 偵測球員。"
    assert len(brief["details"]) == 7
    assert "僅根據摘要" in brief["basis"]
    first = requests[0]
    assert first.url.host == host
    assert "private-" not in first.content.decode()
    assert "test_key" not in first.content.decode()
    assert "public-description" in first.content.decode()
    if anthropic:
        assert first.headers["x-api-key"] == "test_key"
        assert first.url.path == "/v1/messages"
        assert "system" in json.loads(first.content)
    else:
        assert first.headers["Authorization"] == "Bearer test_key"
        assert first.url.path.endswith("/chat/completions")
    assert ai.summarize(PAPER, settings, PROJECTS, db) == brief
    assert len(requests) == 1
    usage = ai.usage(db)
    assert usage["calls"] == 1 and usage["estimated_calls"] == 0
    assert usage["input_tokens"] == 300 and usage["output_tokens"] == 100
    assert usage["cost_usd"] == pytest.approx(0.0017)
    replies.append(chat() if not anthropic else httpx.Response(401))
    ai.summarize({**PAPER, "version": "v3"}, settings, PROJECTS, db)
    assert len(requests) == 2
    assert "test_key" not in "\n".join(db.iterdump())


def test_ollama_is_local_and_no_cloud_budget_needed(db, server):
    requests, replies = server
    tags = httpx.Response(
        200,
        json={
            "models": [
                {"name": "example:latest"},
                {"name": "other:cloud"},
                {"name": "proxy", "remote_host": "remote.example"},
            ]
        },
    )
    replies.extend(
        [
            tags,
            tags,
            httpx.Response(
                200,
                json={
                    "message": {"content": VALID},
                    "prompt_eval_count": 20,
                    "eval_count": 17,
                },
            ),
        ]
    )
    settings = cfg(ai_provider="ollama", monthly_budget_usd=0)
    assert ai.models({"id": "ollama", "kind": "ollama"}) == ["example:latest"]
    assert "error" not in ai.summarize(PAPER, settings, PROJECTS, db)
    request = requests[-1]
    assert str(request.url) == "http://127.0.0.1:11434/api/chat"
    body = json.loads(request.content)
    assert body["format"]["type"] == "object" and body["stream"] is False
    assert "private-description" in request.content.decode()
    assert "private-note" not in request.content.decode()
    assert ai.usage(db)["cost_usd"] == 0 and ai.usage(db)["output_tokens"] == 17


@pytest.mark.parametrize(
    ("provider", "url", "ids", "expected"),
    [
        (
            "nvidia",
            "https://integrate.api.nvidia.com/v1/models",
            ["meta/llama-3.3-70b-instruct", "nvidia/nv-embedqa-e5-v5"],
            ["meta/llama-3.3-70b-instruct"],
        ),
        (
            "gemini",
            "https://generativelanguage.googleapis.com/v1beta/openai/models",
            ["models/gemini-2.5-flash", "models/text-embedding-004"],
            ["gemini-2.5-flash"],
        ),
        (
            "anthropic",
            "https://api.anthropic.com/v1/models?limit=1000",
            ["claude-sonnet-5-5"],
            ["claude-sonnet-5-5"],
        ),
        ("custom", "https://inference.example/v1/models", ["b", "a"], ["a", "b"]),
    ],
)
def test_cloud_model_lists_are_free_listings(provider, url, ids, expected, server):
    requests, replies = server
    replies.append(httpx.Response(200, json={"data": [{"id": i} for i in ids]}))
    assert ai.models({"id": provider, "kind": provider}) == expected
    assert str(requests[0].url) == url and requests[0].method == "GET"
    replies.append(httpx.Response(401, text="private-key"))
    with pytest.raises(ValueError, match="API Key") as error:
        ai.models({"id": provider, "kind": provider})
    assert "private-key" not in str(error.value)


def test_model_list_needs_key_before_http(monkeypatch, server):
    monkeypatch.setenv("NVIDIA_API_KEY", "")
    with pytest.raises(ValueError, match="API Key"):
        ai.models({"id": "nvidia", "kind": "nvidia"})
    with pytest.raises(ValueError):
        ai.models({"id": "unknown", "kind": "unknown"})
    assert not server[0]


@pytest.mark.parametrize(
    "field", ["monthly_budget_usd", "input_usd_per_million", "output_usd_per_million"]
)
def test_fail_closed_on_zero_prices_or_budget(field, db, server):
    with pytest.raises(ValueError, match="預算"):
        ai.test(cfg(**{field: 0}), db)
    assert not server[0] and not ai.usage(db)["calls"]


def test_unconfirmed_costs_remain_reserved(db, server):
    requests, replies = server
    replies.append(httpx.ReadTimeout("sensitive"))
    basic = ai.summarize(PAPER, SETTINGS, PROJECTS, db)
    assert "逾時" in basic["error"] and "sensitive" not in str(basic)
    usage = ai.usage(db)
    assert usage["estimated_calls"] == 1 and usage["cost_usd"] > 0
    with pytest.raises(ValueError, match="剩餘預算不足"):
        ai.test(cfg(monthly_budget_usd=usage["cost_usd"]), db)
    assert len(requests) == 1


def test_auth_rejection_and_bad_json_do_not_leak_or_cache(db, server):
    requests, replies = server
    replies.extend(
        [
            httpx.Response(401, text="private-key"),
            chat("private-output"),
            chat(VALID.replace("summary", "https://example.org")),
            chat(),
        ]
    )
    for fail in range(3):
        result = ai.summarize(PAPER, SETTINGS, [], db)
        assert "未生成中文摘要" in result["basis"]
        assert result.get("error") and "private-" not in str(result)
        assert ai.usage(db)["calls"] == fail
    assert "成功" in ai.test(SETTINGS, db)
    assert len(requests) == 4


def test_invalid_endpoints_blocked_before_http(monkeypatch, server, db):
    monkeypatch.setenv("OLLAMA_BASE_URL", "https://elsewhere.invalid")
    monkeypatch.setenv("CUSTOM_API_BASE_URL", "http://private@bad.example")
    for name in ("ollama", "custom"):
        with pytest.raises(ValueError):
            ai.test(cfg(ai_provider=name), db)
    assert not server[0]


def test_fulltext_on_merged_selected_papers_only(db, server):
    requests, replies = server
    replies.extend(
        [
            httpx.Response(
                200,
                content=b"<article><script>alert()</script>" + b"full-text " * 1800 + b"</article>",
            ),
            chat(),
        ]
    )
    news = {"title": "Update", "kind": "news", "excerpt": "We released code.", "_paper": PAPER}
    settings = cfg(fulltext=True)
    result = ai.summarize(news, settings, [], db)
    assert "正文節錄" in result["basis"]
    assert str(requests[0].url) == "https://arxiv.org/html/2505.99999v2"
    assert "authorization" not in requests[0].headers
    assert b"full-text" in requests[1].content and b"alert()" not in requests[1].content
    assert ai.summarize(news, settings, [], db) == result
    assert len(requests) == 2


def test_pdf_fallback_and_no_redirect(monkeypatch, server):
    requests, replies = server
    monkeypatch.setattr(ai_fulltext.time, "sleep", lambda delay: None)
    replies.extend(
        [
            httpx.Response(404),
            httpx.Response(200, content=b"%PDF-1.4"),
            httpx.Response(302, headers={"location": "http://127.0.0.1"}),
        ]
    )
    monkeypatch.setattr(ai_fulltext, "_pdf", lambda raw: "PDF text " * 300)
    assert "PDF" in ai_fulltext.excerpts(PAPER)[1]
    assert str(requests[1].url) == "https://arxiv.org/pdf/2505.99999v2"
    assert ai_fulltext.excerpts(PAPER) == ("", "")
    assert len(requests) == 3


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "https://arxiv.org.bad/abs/2505.99999",
        "https://arxiv.org/pdf/../1234567",
        "file:///etc/passwd",
    ],
)
def test_arbitrary_paper_endpoints_never_requested(url, server):
    assert ai_fulltext.excerpts({"url": url, "meta": {"pdf_url": url}}) == ("", "")
    assert not server[0]


def test_legacy_settings_become_one_source_card():
    settings = cfg(ai_provider="nvidia", ai_model="meta/llama-3.3-70b-instruct")
    assert settings["ai_mode"] == "enabled" and settings["ai_order"] == ["nvidia"]
    assert settings["ai_sources"] == [
        {
            "id": "nvidia",
            "kind": "nvidia",
            "name": "",
            "base_url": "",
            "model": "meta/llama-3.3-70b-instruct",
            "input_usd_per_million": 3,
            "output_usd_per_million": 8,
        }
    ]
    assert "ai_provider" not in settings and "input_usd_per_million" not in settings
    assert Settings(ai_provider="mock").ai_mode == "mock"
    assert Settings(ai_provider="disabled").ai_mode == "disabled"
    with pytest.raises(ValueError):
        Settings(ai_order=["openai"])
    with pytest.raises(ValueError):
        Settings(ai_sources=[{"id": "openai", "kind": "gemini"}])


def ollama_chat():
    return httpx.Response(
        200, json={"message": {"content": VALID}, "prompt_eval_count": 20, "eval_count": 17}
    )


def test_fallback_order_uses_next_source_and_reports_each_failure(db, server):
    requests, replies = server
    settings = Settings(
        ai_mode="enabled",
        fulltext=False,
        monthly_budget_usd=1,
        ai_sources=[
            {"id": "ollama", "kind": "ollama", "model": "example"},
            {"id": "openai", "kind": "openai", "model": "example"},
            {
                "id": "nvidia",
                "kind": "nvidia",
                "model": "meta/llama",
                "input_usd_per_million": 1,
                "output_usd_per_million": 1,
            },
        ],
        ai_order=["ollama", "openai", "nvidia"],
    ).model_dump()
    # Ollama is down; OpenAI has no prices so it is skipped before any request.
    replies.extend([httpx.ConnectError("down"), chat()])
    brief = ai.summarize(PAPER, settings, [], db)
    assert "error" not in brief and "meta/llama" in brief["basis"]
    assert [r.url.host for r in requests] == ["127.0.0.1", "integrate.api.nvidia.com"]
    replies.extend([httpx.ConnectError("down"), httpx.Response(500)])
    failed = ai.summarize({**PAPER, "version": "v9"}, settings, [], db)
    assert failed["error"].startswith("Ollama：")
    assert "OpenAI：" in failed["error"] and "NVIDIA NIM：模型服務回傳 HTTP 500" in failed["error"]
    replies.append(chat())
    assert ai.test(settings, db, "nvidia").startswith("NVIDIA NIM · meta/llama 測試成功")
    assert "請先在備援順序" in ai.summarize(PAPER, {**settings, "ai_order": []}, [], db)["error"]


def test_added_local_source_needs_no_key_or_budget(monkeypatch, db, server):
    requests, replies = server
    source = {
        "id": "custom-lab",
        "kind": "custom",
        "name": "Lab vLLM",
        "base_url": "http://localhost:8000/v1",
        "model": "qwen",
    }
    settings = Settings(
        ai_mode="enabled", fulltext=False, ai_sources=[source], ai_order=["custom-lab"]
    )
    replies.append(chat())
    assert "error" not in ai.summarize(PAPER, settings.model_dump(), PROJECTS, db)
    assert str(requests[0].url) == "http://localhost:8000/v1/chat/completions"
    assert "Authorization" not in requests[0].headers
    assert "private-description" in requests[0].content.decode()
    monkeypatch.setenv("AI_KEY_CUSTOM_LAB", "lab_key")
    replies.append(chat())
    ai.test(settings.model_dump(), db)
    assert requests[1].headers["Authorization"] == "Bearer lab_key"
    remote = {**source, "base_url": "http://lab.example/v1"}
    with pytest.raises(ValueError, match="HTTPS"):
        ai.models(remote)
    assert len(requests) == 2


def test_added_source_keys_are_accepted_by_name(monkeypatch, tmp_path):
    monkeypatch.setenv("PULSAR_DATA", str(tmp_path))
    monkeypatch.setattr(credentials.os, "name", "posix")
    assert credentials.update({"AI_KEY_CUSTOM_LAB": "x"})["AI_KEY_CUSTOM_LAB"] is True
    with pytest.raises(ValueError):
        credentials.update({"AI_KEY_": "x"})
    with pytest.raises(ValueError):
        credentials.update({"PATH": "x"})
