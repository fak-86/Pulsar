"""Offline delivery tests. Every transport is replaced inside this suite."""

import json

import httpx
import pytest

from pids import notify

SETTINGS = {
    "discord_channel": "123456789012345678",
}


@pytest.fixture
def fakes(monkeypatch):
    requests = []
    replies = []

    def handle(_self, request):
        request.read()
        requests.append(request)
        return replies.pop(0)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "testtoken")
    return requests, replies


def test_notice_becomes_markdown_without_anchors():
    notice = (
        '# 同步\n\n- A &amp; B\n\n<a id="item-12"></a>\n\n### 更新\n\n'
        "[原始來源](<https://example.org/release>) [內部](#item-3)\n"
    )
    (text,) = notify.messages("通知", notice)
    assert text.startswith("**通知**") and "A & B" in text and "內部" in text
    assert "<a id" not in text and "#item-" not in text
    assert "[原始來源](<https://example.org/release>)" in text


def test_one_message_per_item_records_where_it_went(fakes):
    requests, replies = fakes
    posts = [(None, "# 週報"), (7, "一則"), (8, "很長的一行\n" * 500)]
    parts = len(notify.clip(posts[2][1]))
    assert parts > 1
    replies.extend(httpx.Response(200, json={"id": str(n)}) for n in range(2 + parts))
    sent = []
    notify.send("discord", "週報", posts, SETTINGS, lambda *a: sent.append(a))
    channel = SETTINGS["discord_channel"]
    assert sent[0] == (7, channel, "1")
    # A reaction to any part of a long item counts.
    assert sent[1:] == [(8, channel, str(2 + n)) for n in range(parts)]
    assert len(requests) == 2 + parts


def test_long_blocks_are_split_within_discord_limit():
    digest = "## 主題\n\n" + ("- 一句很長的情報重點。\n" * 400) + "\n\n" + "🏐" * 2500
    chunks = notify.messages("週報", digest)
    assert all(len(c.encode("utf-16-le")) // 2 <= notify.LIMIT for c in chunks)
    assert "".join(chunks).count("🏐") == 2500


def test_discord_bot_sends_full_report_as_messages(fakes):
    requests, replies = fakes
    body = "# 本週情報\n\n@everyone [開源專案](#item-1)\n\n" + "🏐" * 2500
    count = len(notify.messages("測試週報", body))
    assert count >= 2
    replies.extend(httpx.Response(200) for _ in range(count * 2))
    for _ in range(2):
        notify.send("discord", "測試週報", body, SETTINGS)
    assert len(requests) == count * 2
    nonces = []
    for req in requests:
        assert str(req.url) == "https://discord.com/api/v10/channels/123456789012345678/messages"
        assert req.headers["Authorization"] == "Bot testtoken"
        assert req.headers["content-type"] == "application/json"
        data = json.loads(req.content)
        assert len(data["content"].encode("utf-16-le")) <= 4000
        assert "#item-1" not in data["content"]
        assert data["allowed_mentions"]["parse"] == [] and data["flags"] == 4
        assert data["enforce_nonce"] and len(data["nonce"]) <= 25
        nonces.append(data["nonce"])
    assert "開源專案" in json.loads(requests[0].content)["content"]
    # Distinct per message, identical when the same digest is sent again.
    assert len(set(nonces)) == count and nonces[:count] == nonces[count:]


def test_discord_reports_partial_delivery(fakes):
    requests, replies = fakes
    replies.extend([httpx.Response(200), httpx.Response(403)])
    with pytest.raises(ValueError, match="1/3"):
        notify.send("discord", "測試", [(None, "A"), (1, "B"), (2, "C")], SETTINGS)
    assert len(requests) == 2


@pytest.mark.parametrize("status", [302, 401, 403, 404, 429, 502])
def test_discord_errors_contain_no_credentials(status, fakes, monkeypatch):
    requests, replies = fakes
    waits = []
    monkeypatch.setattr(notify.time, "sleep", waits.append)
    # A rate limit is retried twice after the wait Discord asks for.
    attempts = 3 if status == 429 else 1
    replies.extend(
        httpx.Response(status, text="testtoken", headers={"Location": "https://a.invalid"})
        for _ in range(attempts)
    )
    with pytest.raises(ValueError, match=str(status)) as exc:
        notify.send("discord", "測試", "測試", SETTINGS)
    assert "testtoken" not in str(exc.value)
    assert len(requests) == attempts and len(waits) == attempts - 1


@pytest.mark.parametrize("channel", ["gmail", "discord", "other"])
def test_missing_credentials_no_send(channel, monkeypatch, fakes):
    monkeypatch.delenv("DISCORD_BOT_TOKEN")
    with pytest.raises(ValueError):
        notify.send(channel, "測試", "內容", SETTINGS)
    assert not fakes[0]
