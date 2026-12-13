"""Shared delivery tracking and Managed Relay transport."""

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from ipaddress import IPv6Address
from time import monotonic
from urllib.parse import unquote
from uuid import uuid4

import aiohttp

URL = "https://push.yakteam.com/v1/notify"
WINDOW = 120
TIMEOUT = aiohttp.ClientTimeout(total=8, ceil_threshold=10)


def normalize_token(value: str) -> str:
    """Accept the hexadecimal device token shown by Yak Phone."""
    token = "".join(value.split()).lower()
    if not re.fullmatch(r"(?:[a-f0-9]{2}){32,128}", token):
        raise ValueError("invalid_token")
    return token


def validate_uri(value: str) -> None:
    """Accept a SIP address with an optional port, never password-bearing userinfo."""
    match = re.fullmatch(
        r"sips?:([^@\s<>]+@)?(\[[0-9a-f:.]+\]|[a-z0-9._-]+)(?::([0-9]{1,5}))?(?:;transport=(?:tcp|udp|tls|ws|wss))?",
        value,
        re.I | re.ASCII,
    )
    if not match:
        raise ValueError("invalid_uri")
    user, host, port = match.groups()
    if user:
        decoded = unquote(user[:-1])
        if ":" in decoded or any(ord(char) < 32 for char in decoded):
            raise ValueError("invalid_uri")
    if port and not 1 <= int(port) <= 65535:
        raise ValueError("invalid_uri")
    if host.startswith("["):
        try:
            IPv6Address(host[1:-1])
        except ValueError:
            raise ValueError("invalid_uri") from None


def validate_field(value: str, limit: int, *, uri: bool = False) -> str:
    """Validate metadata before performing any network I/O."""
    if (
        not value.strip()
        or len(value.encode()) > limit
        or re.search(r"[\x00-\x1f\x7f-\x9f]", value)
    ):
        raise ValueError("invalid_field")
    if uri:
        validate_uri(value)
    return value


def call_payload(uri: str, name: str = "", call_id: str | None = None) -> dict[str, str]:
    return {
        "type": "voip",
        "caller_uri": validate_field(uri, 1024, uri=True),
        "caller_name": validate_field(name, 256) if name else "",
        "call_id": validate_field(str(uuid4()) if call_id is None else call_id, 256),
    }


def message_payload(sender: str, body: str, title: str | None) -> dict[str, str]:
    if not body.strip():
        raise ValueError("empty_message")
    return {
        "type": "message",
        "caller_uri": validate_field(sender, 1024, uri=True),
        "caller_name": "Home Assistant",
        "message_body": body,
        **({"title": validate_field(title, 256)} if title else {}),
    }


@dataclass(frozen=True)
class Result:
    """Non-sensitive delivery metadata."""

    status: str
    time: datetime
    latency: int


class Delivery:
    """Per-device duplicate reservations. Store no phone credentials here."""

    def __init__(self) -> None:
        self.on_result: Callable[[Result], None] | None = None
        self._active: dict[str, asyncio.Task[Result]] = {}
        self._completed: dict[str, tuple[float, Result]] = {}

    async def send(self, token: str, payload: dict[str, str]) -> Result:
        """Share a request and its outcome, including failures, across duplicate calls."""
        start = monotonic()
        if not (call_id := payload.get("call_id")):
            return await self._request(token, payload, start)
        self._completed = {k: item for k, item in self._completed.items() if item[0] > start}
        if cached := self._completed.get(call_id):
            return cached[1]
        if (task := self._active.get(call_id)) is None:
            task = asyncio.create_task(self._deliver(token, payload, start), eager_start=False)
            self._active[call_id] = task
        return await asyncio.shield(task)

    async def _deliver(self, token: str, payload: dict[str, str], start: float) -> Result:
        call_id = payload["call_id"]
        try:
            result = await self._request(token, payload, start)
            if result.status in {"accepted", "unknown_outcome", "timeout", "network_error"}:
                self._completed[call_id] = (start + WINDOW, result)
            return result
        finally:
            self._active.pop(call_id, None)

    async def _request(self, token: str, payload: dict[str, str], start: float) -> Result:
        status = await self._post(token, payload)
        result = Result(status, datetime.now(UTC), round((monotonic() - start) * 1000))
        if self.on_result:
            self.on_result(result)
        return result

    async def _post(self, token, payload):
        raise NotImplementedError


class Relay(Delivery):
    label = "Managed Relay"

    def __init__(self, session: aiohttp.ClientSession) -> None:
        super().__init__()
        self.session = session

    async def _post(self, token, payload):
        try:
            async with self.session.post(
                URL, json={**payload, "token": token}, timeout=TIMEOUT, allow_redirects=False
            ) as response:
                code = response.status
                if 200 <= code < 300:
                    status = "accepted"
                elif 300 <= code < 500 and code != 408:
                    status = "rate_limited" if code == 429 else "rejected"
                else:
                    status = "unknown_outcome"
        except aiohttp.ClientConnectorError, aiohttp.ConnectionTimeoutError:
            # No HTTP request reached the relay. Allow a new explicit attempt.
            status = "connection_failed"
        except TimeoutError:
            status = "timeout"
        except aiohttp.ClientError, OSError:
            status = "network_error"
        return status
