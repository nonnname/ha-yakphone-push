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
    assert (await relay.send("dummy", payload)).status == "accepted"
    assert session.post.call_count == 2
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
    assert (await relay.send("dummy", payload)).status == status
    assert session.post.call_count == 1 + int(retry)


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
    assert await relay.send("sensitive", payload) is result
    session.post.assert_called_once()


async def test_messages_are_independent():
    session = fake()
    relay = api.Relay(session)
    payload = api.message_payload(URI, "Hello 🌍", None)
    assert "title" not in payload and payload["type"] == "message"
    for _ in range(2):
        assert (await relay.send("dummy", payload)).status == "accepted"
    assert session.post.call_count == 2


@pytest.mark.parametrize(
    "uri",
    [
        "sip:user:password@example.invalid",
        "sip:user%3Asecret@host",
        "sips:a:b@[::1]:5061",
        "sip:user@host:99999",
    ],
)
def test_reject_credentials_and_bad_ports(uri):
    with pytest.raises(ValueError, match="invalid_uri"):
        parse_phone({"name": "Phone", TOKEN: "a" * 64, SENDER: uri})
    with pytest.raises(ValueError, match="invalid_uri"):
        api.call_payload(uri)
    with pytest.raises(ValueError, match="invalid_uri"):
        api.message_payload(uri, "hello", None)


@pytest.mark.parametrize(
    "uri",
    [
        "sip:user@host:5060",
        "sips:+101@[2001:db8::1]:5061",
        "sip:host:5060",
        "sip:user@example.invalid",
    ],
)
def test_valid_addresses(uri):
    assert api.call_payload(uri)["caller_uri"] == uri


async def test_dns_failure_allows_explicit_retry():
    session = fake()
    session.post.side_effect = aiohttp.ClientConnectorDNSError(None, OSError("DNS"))
    relay = api.Relay(session)
    payload = api.call_payload(URI)
    assert (await relay.send("dummy", payload)).status == "connection_failed"
    assert session.post.call_count == 1
    session.post.side_effect = None
    assert (await relay.send("dummy", payload)).status == "accepted"
    assert session.post.call_count == 2
    assert api.TIMEOUT.total == 8 and api.TIMEOUT.ceil_threshold > 8


@pytest.mark.parametrize("cancel_first", [False, True])
async def test_duplicate_waits_for_failure_without_double_counting(cancel_first):
    from types import SimpleNamespace

    from homeassistant.exceptions import HomeAssistantError

    from custom_components.yakphone_push.phone import Phone

    started = asyncio.Event()
    release = asyncio.Event()

    async def delayed():
        started.set()
        await release.wait()
        return SimpleNamespace(status=401)

    session = fake()
    session.post.return_value.__aenter__.side_effect = delayed
    phone = Phone(SimpleNamespace(data={TOKEN: "dummy"}), api.Relay(session))
    payload = api.call_payload(URI)
    first = asyncio.create_task(phone.send(payload))
    await asyncio.wait_for(started.wait(), 1)
    second = asyncio.create_task(phone.send(payload))
    await asyncio.sleep(0)
    assert not second.done()
    if cancel_first:
        first.cancel()
    release.set()
    results = await asyncio.gather(first, second, return_exceptions=True)
    assert isinstance(results[0], asyncio.CancelledError if cancel_first else HomeAssistantError)
    assert isinstance(results[1], HomeAssistantError)
    session.post.assert_called_once()
    assert phone.errors == 1 and phone.last.status == "rejected"


async def test_sensor_failure_cannot_resend_successful_call(caplog):
    from types import SimpleNamespace

    from custom_components.yakphone_push.phone import Phone

    session = fake(204)
    phone = Phone(SimpleNamespace(data={TOKEN: "dummy"}), api.Relay(session))
    broken = MagicMock(side_effect=RuntimeError("secret details"))
    healthy = MagicMock()
    phone.listeners.update([broken, healthy])
    payload = api.call_payload(URI)
    await phone.send(payload)
    await phone.send(payload)
    session.post.assert_called_once()
    healthy.assert_called_once()
    assert phone.errors == 0 and phone.last.status == "accepted"
    assert "secret details" not in caplog.text


def test_reconfigure_never_echoes_a_legacy_password():
    from types import SimpleNamespace

    import probatio
    from homeassistant.helpers import config_validation as cv

    from custom_components.yakphone_push.config_flow import phone_schema

    current = SimpleNamespace(title="Phone", data={SENDER: "sip:user:password123@host"})
    fields = probatio.to_field_list(phone_schema(current), custom_serializer=cv.custom_serializer)
    assert "password123" not in str(fields)
    uri = "sip:100@[::1]:5060;transport=tcp"
    assert api.call_payload(uri)["caller_uri"] == uri
