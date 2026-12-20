"""Offline delivery tests. Every transport is replaced inside this suite."""

import json
from email import policy
from email.parser import BytesParser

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


def test_notification_highlights_link_to_original_sources():
    digest = (
        "# 本週科技週報\n## 本週重點\n\n1. [更新](#item-12)\n\n## AI 技術進展\n\n"
        '<a id="item-12"></a>\n\n### 更新\n\n[原始來源](<https://example.org/release>)\n'
    )
    preview = notify._preview("週報", digest)
    assert "[更新](<https://example.org/release>)" in preview
    assert "###" not in preview and "#item-" not in preview
    assert notify._external_links(digest).count("https://example.org/release") == 2


def test_discord_bot_includes_full_report_and_disables_mentions(fakes):
    requests, replies = fakes
    replies.extend([httpx.Response(200), httpx.Response(200)])
    body = "# 本週情報\n@everyone [開源專案](#item-1)\n" + "🏐" * 2500
    for _ in range(2):
        notify.send("discord", "測試週報", body, SETTINGS)
    nonces = set()
    for req in requests:
        assert str(req.url) == "https://discord.com/api/v10/channels/123456789012345678/messages"
        assert req.headers["Authorization"] == "Bot testtoken"
        raw = f"Content-Type: {req.headers['content-type']}\r\n\r\n".encode() + req.content
        multipart = BytesParser(policy=policy.default).parsebytes(raw)
        payload, file = multipart.iter_parts()
        data = json.loads(payload.get_payload(decode=True))
        assert len(data["content"].encode("utf-16-le")) <= 4000
        assert "開源專案" in data["content"] and "#item-1" not in data["content"]
        assert data["allowed_mentions"]["parse"] == [] and data["flags"] == 4
        assert data["enforce_nonce"] and len(data["nonce"]) <= 25
        nonces.add(data["nonce"])
        assert file.get_filename() == "pulsar.md"
        assert file.get_payload(decode=True) == body.encode()
    assert len(nonces) == 1


@pytest.mark.parametrize("status", [302, 401, 403, 404, 429, 502])
def test_discord_errors_contain_no_credentials(status, fakes):
    requests, replies = fakes
    replies.append(
        httpx.Response(status, text="testtoken", headers={"Location": "https://a.invalid"})
    )
    with pytest.raises(ValueError, match=str(status)) as exc:
        notify.send("discord", "測試", "測試", SETTINGS)
    assert "testtoken" not in str(exc.value)
    assert len(requests) == 1


@pytest.mark.parametrize("channel", ["gmail", "discord", "other"])
def test_missing_credentials_no_send(channel, monkeypatch, fakes):
    monkeypatch.delenv("DISCORD_BOT_TOKEN")
    with pytest.raises(ValueError):
        notify.send(channel, "測試", "內容", SETTINGS)
    assert not fakes[0]
