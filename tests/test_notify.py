"""Offline delivery tests. Every transport is replaced inside this suite."""

import json
import smtplib
import ssl
from email import policy
from email.parser import BytesParser
from unittest.mock import MagicMock

import httpx
import pytest

from pids import notify

SETTINGS = {
    "gmail_sender": "sender@example.com",
    "gmail_recipient": "receiver@example.net",
    "discord_channel": "123456789012345678",
}


@pytest.fixture
def fakes(monkeypatch):
    smtp = MagicMock()
    monkeypatch.setattr(smtplib, "SMTP_SSL", smtp)
    requests = []
    replies = []

    def handle(_self, request):
        request.read()
        requests.append(request)
        return replies.pop(0)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", handle)
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "test only")
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "testtoken")
    return smtp, requests, replies


def test_gmail_delivers_plain_text_and_utf8_attachment(fakes):
    smtp, requests, _ = fakes
    body = "# 本週研究\n  \n溫度與速度\n<script>ignored</script>"
    notify.send("gmail", "Pulsar 週報", body, SETTINGS)
    assert not requests
    assert smtp.call_args.args == ("smtp.gmail.com", 465)
    context = smtp.call_args.kwargs["context"]
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    session = smtp.return_value.__enter__.return_value
    session.login.assert_called_once_with(SETTINGS["gmail_sender"], "testonly")
    message = session.send_message.call_args.args[0]
    assert message["Subject"] == "Pulsar 週報"
    assert message["To"] == SETTINGS["gmail_recipient"]
    assert message.get_body(("plain",)).get_content().strip() == body
    html = message.get_body(("html",)).get_content()
    assert "本週研究" in html and "<script>" not in html
    (attachment,) = message.iter_attachments()
    assert attachment.get_filename() == "pulsar.md"
    assert attachment.get_payload(decode=True) == body.encode()
    assert "testonly" not in str(message)


def test_email_has_no_embedded_media_or_non_web_links():
    html = notify._email_html(
        "![tracker](https://tracker.example/image.png) [local](file:///etc/passwd) "
        "[source](https://test.example/) [x](javascript:alert())"
    )
    assert "<img" not in html and 'href="file:' not in html
    assert 'href="javascript:' not in html and 'href="https://test.example/' in html


def test_notification_highlights_link_to_original_sources():
    digest = (
        "# 本週科技週報\n## 本週重點\n\n1. [更新](#item-12)\n\n## AI 技術進展\n\n"
        '<a id="item-12"></a>\n\n### 更新\n\n[原始來源](<https://example.org/release>)\n'
    )
    preview = notify._preview("週報", digest)
    assert "[更新](<https://example.org/release>)" in preview
    assert "###" not in preview and "#item-" not in preview
    assert notify._external_links(digest).count("https://example.org/release") == 2


@pytest.mark.parametrize(
    "address",
    [
        "invalid",
        "missing@",
        "",
        "a@example.com\r\nBcc: b@example.com",
        "a@example.com, b@example.com",
        "<recipient@example.com>",
    ],
)
def test_mailbox_must_be_a_single_email_address(address, fakes):
    with pytest.raises(ValueError, match="信箱"):
        notify.send("gmail", "安全測試", "內容", {**SETTINGS, "gmail_recipient": address})
    assert not fakes[0].called


def test_gmail_error_is_safe(fakes):
    smtp, _, _ = fakes
    smtp.return_value.__enter__.return_value.login.side_effect = smtplib.SMTPAuthenticationError(
        535,
        b"testonly",
    )
    with pytest.raises(ValueError, match="驗證失敗") as exc:
        notify.send("gmail", "測試", "測試", SETTINGS)
    assert "testonly" not in str(exc.value)


def test_discord_bot_includes_full_report_and_disables_mentions(fakes):
    smtp, requests, replies = fakes
    replies.extend([httpx.Response(200), httpx.Response(200)])
    body = "# 本週情報\n@everyone [開源專案](#item-1)\n" + "🏐" * 2500
    for _ in range(2):
        notify.send("discord", "測試週報", body, SETTINGS)
    assert not smtp.called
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
    _, requests, replies = fakes
    replies.append(
        httpx.Response(status, text="testtoken", headers={"Location": "https://a.invalid"})
    )
    with pytest.raises(ValueError, match=str(status)) as exc:
        notify.send("discord", "測試", "測試", SETTINGS)
    assert "testtoken" not in str(exc.value)
    assert len(requests) == 1


@pytest.mark.parametrize("channel", ["gmail", "discord", "other"])
def test_missing_credentials_no_send(channel, monkeypatch, fakes):
    monkeypatch.delenv("GMAIL_APP_PASSWORD")
    monkeypatch.delenv("DISCORD_BOT_TOKEN")
    with pytest.raises(ValueError):
        notify.send(channel, "測試", "內容", SETTINGS)
    assert not fakes[0].called and not fakes[1]
