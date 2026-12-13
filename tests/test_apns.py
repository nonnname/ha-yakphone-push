"""Offline tests of the direct Yak Phone APNs protocol."""

import base64
import hmac
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpcore2 as httpcore
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from custom_components.yakphone_push import api, apns
from custom_components.yakphone_push.config_flow import parse_phone
from custom_components.yakphone_push.const import CONF_YAK_PHONE_PUSH_TOKEN as TOKEN

secret = base64.b64encode(bytes(range(32))).decode()
voice = "ad" * 32
alert = "bc" * 32
uri = "sip:user@example.invalid"


@pytest.mark.parametrize("call", [True, False])
async def test_encrypted_delivery(call):
    key = ec.generate_private_key(ec.SECP256R1())
    pool = AsyncMock()
    pool.request.return_value = httpcore.Response(200, content=b"")
    provider = apns.AppleProvider("team", "kid", key, pool)
    client = apns.Direct(provider, secret, alert)
    payload = (
        api.call_payload(uri, "Caller", "unique")
        if call
        else api.message_payload(uri, "Private", "Sender")
    )
    assert (await client.send(voice, payload)).status == "accepted"
    if call:
        await client.send(voice, payload)
    pool.request.assert_awaited_once()
    args, kwargs = pool.request.call_args
    assert args == ("POST", "https://api.push.apple.com/3/device/" + (voice if call else alert))
    headers = kwargs["headers"]
    topic = "com.yakteam.phone.voip" if call else "com.yakteam.phone"
    assert headers["apns-topic"] == topic
    assert headers["apns-push-type"] == ("voip" if call else "alert")
    assert headers.get("apns-expiration") == ("0" if call else None)
    assert provider.authorization() == headers["authorization"]
    assert (
        jwt.decode(headers["authorization"][7:], key.public_key(), algorithms=["ES256"])["iss"]
        == "team"
    )
    assert uri.encode() not in kwargs["content"]
    body = json.loads(kwargs["content"])
    kind = "call" if call else "message"
    assert body["yak_kind"] == kind and body["yak_version"] == 1
    assert body["aps"] == {} if call else body["aps"]["mutable-content"] == 1
    raw = base64.b64decode(body["yak_encrypted"])
    label = "yakphone-push/aes-256-gcm/v1"
    derived = hmac.digest(bytes(range(32)), label.encode(), "sha256")
    decoded = json.loads(
        AESGCM(derived).decrypt(raw[:12], raw[12:], f"{label}|{kind}|{topic}".encode())
    )
    assert decoded["version"] == 1 and decoded["timestamp"] and decoded["nonce"]
    assert decoded["caller_uri"] == uri
    assert decoded["call_id"] == "unique" if call else decoded["message_body"] == "Private"


@pytest.mark.parametrize(
    "status,expected",
    [
        (410, "invalid_device_token"),
        (403, "provider_rejected"),
        (429, "rate_limited"),
        (503, "unknown_outcome"),
        (302, "rejected"),
    ],
)
async def test_errors(status, expected):
    pool = AsyncMock()
    pool.request.return_value = httpcore.Response(
        status, content=b'{"reason":"Unregistered"}' if status == 410 else b""
    )
    pool.request.return_value.read()
    client = apns.Direct(
        apns.AppleProvider("team", "kid", ec.generate_private_key(ec.SECP256R1()), pool), secret
    )
    assert (await client.send(voice, api.call_payload(uri))).status == expected
    assert (
        await client.send(voice, api.message_payload(uri, "test", None))
    ).status == "alert_token_missing"
    pool.request.assert_awaited_once()


def test_reconfigure_and_validate(tmp_path):
    values = {
        TOKEN: voice,
        "sender_uri": uri,
        "name": "Phone",
        "direct_apns": True,
        "push_secret": secret,
        "alert_token": alert,
    }
    _, data = parse_phone(values)
    current = SimpleNamespace(data=data)
    edit = {"name": "Renamed", "sender_uri": uri, "direct_apns": True}
    assert parse_phone(edit, current=current)[1] == data
    assert parse_phone({**edit, "direct_apns": False}, current=current)[1] == {
        TOKEN: voice,
        "sender_uri": uri,
    }
    with pytest.raises(ValueError, match="invalid_push_secret"):
        parse_phone({**edit, TOKEN: "cd" * 32}, current=current)
    with pytest.raises(ValueError, match="invalid_alert"):
        parse_phone({**values, "alert_token": voice})
    with pytest.raises(ValueError, match="enable_direct"):
        parse_phone({**values, "direct_apns": False})
    fake = tmp_path / "signer"
    fake.write_bytes(b"invalid")
    with pytest.raises(ValueError, match="invalid_signer"):
        apns.AppleProvider.load(fake)
