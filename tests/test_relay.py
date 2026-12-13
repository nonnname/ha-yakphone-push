"""Exercise the transport with synthetic data only."""

import asyncio
from unittest.mock import MagicMock

import aiohttp
import pytest

from custom_components.yakphone_push import api
from custom_components.yakphone_push.config_flow import parse_phone
from custom_components.yakphone_push.const import CONF_YAK_PHONE_PUSH_TOKEN as TOKEN
from custom_components.yakphone_push.const import SENDER

URI = "sip:101@example.invalid"


def fake(code=200):
    session = MagicMock()
    session.post.return_value.__aenter__.return_value.status = code
    return session


@pytest.mark.parametrize("value", ["", " ", "xy" * 32, "hello", "a" * 65])
def test_bad_token(value):
    with pytest.raises(ValueError, match="invalid_token"):
        api.normalize_token(value)


def test_paste_and_keep():
    from types import SimpleNamespace

    name, data = parse_phone({"name": " Test ", TOKEN: "AB " * 16 + "\n" + "AB" * 16, SENDER: URI})
    assert name == "Test" and data[TOKEN] == "ab" * 32
    old = SimpleNamespace(data=data)
    assert parse_phone({"name": "New", SENDER: URI}, [old], old) == ("New", data)


@pytest.mark.parametrize(
    "uri,name,cid", [("foo", "", None), (URI, "🍏" * 65, None), (URI, "", ""), (URI, "", "a\n")]
)
def test_invalid_metadata(uri, name, cid):
    with pytest.raises(ValueError):
        api.call_payload(uri, name, cid)


async def test_concurrent_duplicate_and_expiry(monkeypatch):
    session = fake()
    relay = api.Relay(session)
    clock = [0]
    monkeypatch.setattr(api, "monotonic", lambda: clock[0])
    payload = api.call_payload(URI, "Test", "first")
    await asyncio.gather(*(relay.send("dummy", payload) for _ in range(8)))
    session.post.assert_called_once_with(
        "https://push.yakteam.com/v1/notify",
        json={
            "token": "dummy",
            "caller_uri": URI,
            "caller_name": "Test",
            "call_id": "first",
            "type": "voip",
        },
        timeout=api.TIMEOUT,
        allow_redirects=False,
    )
    assert await relay.send("dummy", api.call_payload(URI, "Test", "second"))
    clock[0] = 119.999
    assert await relay.send("dummy", payload) is None
    clock[0] = 120
    assert await relay.send("dummy", payload)
    assert session.post.call_count == 3


@pytest.mark.parametrize(
    "code,status,retry",
    [
        (204, "accepted", False),
        (302, "rejected", True),
        (401, "rejected", True),
        (429, "rate_limited", True),
        (503, "unknown_outcome", False),
        (408, "unknown_outcome", False),
    ],
)
async def test_status(code, status, retry):
    session = fake(code)
    relay = api.Relay(session)
    payload = api.call_payload(URI)
    assert (await relay.send("dummy", payload)).status == status
    session.post.assert_called_once()
    assert bool(await relay.send("dummy", payload)) == retry


@pytest.mark.parametrize(
    "error,status", [(TimeoutError, "timeout"), (aiohttp.ClientConnectionError, "network_error")]
)
async def test_ambiguous_network_failure(error, status):
    session = fake()
    session.post.side_effect = error("sensitive")
    relay = api.Relay(session)
    payload = api.call_payload(URI)
    result = await relay.send("sensitive", payload)
    assert result.status == status and "sensitive" not in repr(result)
    assert await relay.send("sensitive", payload) is None
    session.post.assert_called_once()


async def test_messages_are_independent():
    session = fake()
    relay = api.Relay(session)
    payload = api.message_payload(URI, "Hello 🌍", None)
    assert "title" not in payload and payload["type"] == "message"
    for _ in range(2):
        assert (await relay.send("dummy", payload)).status == "accepted"
    assert session.post.call_count == 2
