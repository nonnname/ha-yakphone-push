"""Direct production APNs delivery for the App Store build of Yak Phone."""

import ast
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import secrets
import ssl
import time
from contextvars import ContextVar
from pathlib import Path
from uuid import uuid4

import httpcore2 as httpcore
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .api import Delivery, normalize_token

ORIGIN = "https://api.push.apple.com"
APP = "com.yakteam.phone"
TOPIC = APP + ".voip"
LABEL = "yakphone-push/aes-256-gcm/v1"
KEY_FILE = ".secrets/yakphone-apns.txt"
# Exact bytes of python/apns_credentials.py at HaoQiUK/yakphone-push e03d45d.
CREDENTIAL_DIGEST = "4370f1193f6c6218be2597091783921fefd95a85df64e0b8cf0a56c61144b411"
_PRIVATE = ContextVar("yak_apns_request", default=False)


def _redact_hpack(record):
    """HPACK debug logs include the device path and authorization header."""
    return not _PRIVATE.get()


def decode_secret(value: str) -> bytes:
    try:
        raw = base64.b64decode("".join(value.split()), validate=True)
    except ValueError:
        raise ValueError("invalid_push_secret") from None
    if len(raw) != 32:
        raise ValueError("invalid_push_secret")
    return raw


def _json(data: dict) -> bytes:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def encrypted_body(key: bytes, payload: dict[str, str]) -> bytes:
    """Encode the YakPhone v1 encrypted envelope with a fresh IV per delivery."""
    is_call = payload["type"] == "voip"
    kind, topic, limit = ("call", TOPIC, 5120) if is_call else ("message", APP, 4096)
    if is_call:
        content = {
            "version": 1,
            "timestamp": int(time.time()),
            "nonce": str(uuid4()),
            "caller_uri": payload["caller_uri"],
            "caller_name": payload["caller_name"],
            "call_id": payload["call_id"],
        }
        aps = {}
    else:
        content = {
            "version": 1,
            "timestamp": int(time.time()),
            "nonce": str(uuid4()),
            "type": "message",
            "caller_uri": payload["caller_uri"],
            "caller_name": payload.get("title") or payload["caller_name"],
            "message_body": payload["message_body"],
        }
        aps = {
            "alert": {"title": "YakPhone", "loc-key": "push.direct.encrypted_message"},
            "sound": "default",
            "content-available": 1,
            "mutable-content": 1,
        }
    iv = secrets.token_bytes(12)
    ciphertext = AESGCM(key).encrypt(iv, _json(content), f"{LABEL}|{kind}|{topic}".encode())
    body = _json(
        {
            "aps": aps,
            "yak_encrypted": base64.b64encode(iv + ciphertext).decode(),
            "yak_algorithm": "A256GCM",
            "yak_kind": kind,
            "yak_version": 1,
        }
    )
    if len(body) > limit:
        raise ValueError("payload_too_large")
    return body


class AppleProvider:
    """One HTTP/2 pool and provider token per HA installation."""

    def __init__(self, team, kid, key, pool):
        self._team, self._kid, self._key = team, kid, key
        self._pool = pool
        self._issued = None
        self._jwt = None

    @classmethod
    def load(cls, filename: str):
        """Read pinned literal data off the event loop. Never run downloaded code."""
        raw = Path(filename).read_bytes()
        if hashlib.sha256(raw).hexdigest() != CREDENTIAL_DIGEST:
            raise ValueError("invalid_signer")
        values = {
            node.targets[0].id: ast.literal_eval(node.value)
            for node in ast.parse(raw).body
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
        }
        signing = serialization.load_pem_private_key(values["PRIVATE_KEY"], password=None)
        if not isinstance(signing, ec.EllipticCurvePrivateKey) or not isinstance(
            signing.curve, ec.SECP256R1
        ):
            raise ValueError("invalid_signer")
        pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl.create_default_context(),
            http1=False,
            http2=True,
            retries=0,
            max_connections=2,
            keepalive_expiry=300,
        )
        return cls(values["TEAM_ID"], values["KEY_ID"], signing, pool)

    def authorization(self) -> str:
        now = int(time.time())
        if self._issued is None or not 0 <= now - self._issued < 2700:
            self._jwt = jwt.encode(
                {"iss": self._team, "iat": now},
                self._key,
                algorithm="ES256",
                headers={"kid": self._kid},
            )
            self._issued = now
        return "bearer " + self._jwt

    async def close(self):
        await self._pool.aclose()

    async def post(self, token: str, body: bytes, is_call: bool) -> str:
        headers = {
            "authorization": self.authorization(),
            "apns-topic": TOPIC if is_call else APP,
            "apns-push-type": "voip" if is_call else "alert",
            "apns-priority": "10",
            "apns-id": str(uuid4()),
            "content-type": "application/json",
        }
        if is_call:
            headers["apns-expiration"] = "0"
        guard = _PRIVATE.set(True)
        try:
            async with asyncio.timeout(8):
                response = await self._pool.request(
                    "POST",
                    ORIGIN + "/3/device/" + normalize_token(token),
                    headers=headers,
                    content=body,
                )
        except httpcore.ConnectError, httpcore.ConnectTimeout, httpcore.PoolTimeout:
            return "connection_failed"
        except TimeoutError, httpcore.TimeoutException:
            return "timeout"
        except OSError, httpcore.NetworkError, httpcore.ProtocolError:
            return "network_error"
        finally:
            _PRIVATE.reset(guard)
        if response.status == 200:
            return "accepted"
        if response.status == 429:
            return "rate_limited"
        if response.status >= 500 or response.status == 408:
            return "unknown_outcome"
        try:
            error = json.loads(response.content)
        except ValueError, TypeError:
            error = {}
        reason = error.get("reason") if isinstance(error, dict) else None
        if reason in ("BadDeviceToken", "DeviceTokenNotForTopic", "Unregistered"):
            return "invalid_device_token"
        if response.status == 403:
            return "provider_rejected"
        return "rejected"


async def get_provider(hass):
    """Create the shared provider lazily without contacting Apple."""
    from .const import DOMAIN

    state = hass.data.setdefault(DOMAIN, {})
    async with state.setdefault("provider_lock", asyncio.Lock()):
        if "provider" not in state:
            provider = await hass.async_add_executor_job(
                AppleProvider.load, hass.config.path(KEY_FILE)
            )
            for name in ("hpack.hpack", "hpack.table"):
                logging.getLogger(name).addFilter(_redact_hpack)
            state["provider"] = provider
        return state["provider"]


async def close_provider(hass):
    from .const import DOMAIN

    if provider := hass.data[DOMAIN].pop("provider", None):
        await provider.close()
        for name in ("hpack.hpack", "hpack.table"):
            logging.getLogger(name).removeFilter(_redact_hpack)


class Direct(Delivery):
    label = "Direct APNs"

    def __init__(self, provider, secret: str, alert_token: str = ""):
        super().__init__()
        self.provider = provider
        self._key = hmac.digest(decode_secret(secret), LABEL.encode(), "sha256")
        self._alert = alert_token

    async def _post(self, token, payload):
        if self.provider is None:
            return "signer_unavailable"
        is_call = payload["type"] == "voip"
        if not is_call and not self._alert:
            return "alert_token_missing"
        try:
            body = encrypted_body(self._key, payload)
        except ValueError:
            return "payload_too_large"
        try:
            return await self.provider.post(token if is_call else self._alert, body, is_call)
        except Exception:
            # Never include the request path, authorization header or Apple response.
            return "unknown_outcome"
