"""Discord inbox against a fake channel. No network, no real token."""

import json
from datetime import timedelta
from urllib.parse import parse_qs, unquote

import httpx
import pytest
from test_core import END, database, event, insert  # noqa: F401 - shared fixture

from pids import db, inbox, library, watch
from pids.schema import iso

CHANNEL = "123456789012345678"


class Channel:
    def __init__(self):
        self.messages = {}
        self.acks = []
        self.status = 200

    def add(self, message_id, content="", bot=False, **fields):
        self.messages[int(message_id)] = {
            "id": str(message_id),
            "type": 0,
            "content": content,
            "author": {"id": "1", "bot": bot},
        } | fields

    def handle(self, _transport, request):
        assert request.headers["Authorization"] == "Bot testtoken"
        path = unquote(request.url.path)
        assert path.startswith(f"/api/v10/channels/{CHANNEL}/messages")
        if request.method == "PUT":
            self.acks.append((path.split("/")[-4], path.split("/")[-2]))
            return httpx.Response(204)
        if self.status != 200:
            return httpx.Response(self.status, text="testtoken")
        query = {k: int(v[0]) for k, v in parse_qs(request.url.query.decode()).items()}
        ids = sorted(self.messages)
        if "after" in query:
            ids = [i for i in ids if i > query["after"]][: query["limit"]]
        else:
            ids = [i for i in ids if i < query.get("before", 1 << 63)][-query["limit"] :]
        return httpx.Response(200, json=[self.messages[i] for i in reversed(ids)])


@pytest.fixture
def channel(monkeypatch, database):  # noqa: F811
    fake = Channel()
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *a: fake.handle(*a))
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "testtoken")
    db.put(database, "settings", {"discord_channel": CHANNEL})
    return fake


def at(**delta):
    return inbox.snowflake(END + timedelta(**delta))


def track(conn, message_id, item_id):
    conn.execute(
        "INSERT INTO discord_posts VALUES(?,?,?,?,0)", (str(message_id), CHANNEL, item_id, iso(END))
    )


def terms(conn):
    return sorted(w["term"] for w in watch.listing(conn))


def test_messages_sent_while_offline_are_queued_once(channel, database):  # noqa: F811
    channel.add(at(hours=-1), "sent before the first poll")
    inbox.poll(database, END)
    assert terms(database) == []
    # Two days without the computer, with more than one page of messages.
    channel.add(at(hours=1), "gaussian splatting\n- <@99> 排球 戰術\nhttps://example.org/x")
    for n in range(120):
        channel.add(at(hours=2, seconds=n), "週報", bot=True)
    channel.add(at(hours=3), "pi roam")
    channel.add(at(hours=4), "https://example.org/only-a-link")
    back = END + timedelta(days=2)
    assert inbox.poll(database, back)["queued"] == 3
    assert terms(database) == ["gaussian splatting", "pi roam", "排球 戰術"]
    assert [emoji for _, emoji in channel.acks] == ["✅", "✅", "❓"]
    assert inbox.poll(database, back)["queued"] == 0 and len(channel.acks) == 3
    assert inbox.status(database)["error"] == ""


def test_reaction_saves_the_item_and_unsaving_sticks(channel, database):  # noqa: F811
    insert(database, event("a"), event("b"), event("c"))
    for item_id in (1, 2, 3):
        channel.add(at(minutes=item_id), "情報", bot=True)
        track(database, at(minutes=item_id), item_id)
    first = channel.messages[at(minutes=1)]
    first["reactions"] = [{"count": 1, "me": False, "emoji": {"name": "🔥"}}]
    # The Bot's own reaction is not the user's.
    channel.messages[at(minutes=2)]["reactions"] = [{"count": 1, "me": True}]
    assert inbox.poll(database, END + timedelta(days=5))["saved"] == 1
    saved = library.query(database, saved=True)["items"]
    assert [i["key"] for i in saved] == ["a"] and not saved[0]["feedback"]["later"]
    library.feedback(database, 1, {"saved": False})
    assert inbox.poll(database, END + timedelta(days=5))["saved"] == 0
    assert library.query(database, saved=True)["total"] == 0


def test_blank_text_waits_for_the_message_content_intent(channel, database):  # noqa: F811
    inbox.poll(database, END)
    channel.add(at(hours=1), "")
    inbox.poll(database, END + timedelta(hours=2))
    assert "Message Content Intent" in inbox.status(database)["error"]
    # Once it is on, Discord returns the text of the same message.
    channel.add(at(hours=1), "gaussian splatting")
    assert inbox.poll(database, END + timedelta(hours=3))["queued"] == 1
    assert inbox.status(database)["error"] == ""


def test_errors_are_kept_without_credentials(channel, database):  # noqa: F811
    insert(database, event("a"))
    track(database, at(minutes=1), 1)
    inbox.poll(database, END)
    assert "讀取訊息歷史" in inbox.status(database)["error"]
    channel.status = 403
    inbox.poll(database, END)
    state = db.get(database, inbox.STATE)
    assert "403" in state["error"] and "testtoken" not in json.dumps(state)


def test_switched_off_means_no_request(channel, database, monkeypatch):  # noqa: F811
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda *a: pytest.fail("request"))
    db.put(database, "settings", {"discord_channel": CHANNEL, "discord_inbox": False})
    assert inbox.poll(database, END) == {"saved": 0, "queued": 0}
