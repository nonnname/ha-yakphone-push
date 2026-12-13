"""Send one request to Yak Managed Relay without following redirects."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from uuid import uuid4

import aiohttp

URL = "https://push.yakteam.com/v1/notify"
WINDOW = 120
TIMEOUT = aiohttp.ClientTimeout(total=8)


def normalize_token(value: str) -> str:
    """Accept the hexadecimal device token shown by Yak Phone."""
    token = "".join(value.split()).lower()
    if not re.fullmatch(r"(?:[a-f0-9]{2}){32,128}", token):
        raise ValueError("invalid_token")
    return token


def validate_field(value: str, limit: int, *, uri: bool = False) -> str:
    """Validate metadata before performing any network I/O."""
    if (
        not value.strip()
        or len(value.encode()) > limit
        or re.search(r"[\x00-\x1f\x7f-\x9f]", value)
    ):
        raise ValueError("invalid_field")
    if uri and not re.fullmatch(r"sips?:[^\s@<>]+(?:@[^\s@<>]+)?", value, re.I):
        raise ValueError("invalid_uri")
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


class Relay:
    """Per-device duplicate reservations. Store no phone credentials here."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self.session = session
        self._pending: dict[str, float] = {}

    async def send(self, token: str, payload: dict[str, str]) -> Result | None:
        """Reserve before awaiting. A duplicate performs no request."""
        start = monotonic()
        call_id = payload.get("call_id")
        if call_id:
            self._pending = {k: t for k, t in self._pending.items() if t > start}
            if call_id in self._pending:
                return None
            self._pending[call_id] = start + WINDOW

        try:
            async with self.session.post(
                URL, json={**payload, "token": token}, timeout=TIMEOUT, allow_redirects=False
            ) as response:
                code = response.status
                if 200 <= code < 300:
                    status = "accepted"
                elif 300 <= code < 500 and code != 408:
                    status = "rate_limited" if code == 429 else "rejected"
                    if call_id:
                        self._pending.pop(call_id, None)
                else:
                    status = "unknown_outcome"
        except TimeoutError:
            status = "timeout"
        except aiohttp.ClientError, OSError:
            status = "network_error"
        return Result(status, datetime.now(UTC), round((monotonic() - start) * 1000))
