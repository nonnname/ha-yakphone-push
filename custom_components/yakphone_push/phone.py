"""Shared state for the entities belonging to one phone."""

import logging
from collections.abc import Callable
from hashlib import sha256
from typing import Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .api import Delivery, Result
from .const import ALERT, CONF_YAK_PHONE_PUSH_TOKEN, DIRECT, DOMAIN, SECRET

_LOGGER = logging.getLogger(__name__)


def fingerprint(subentry):
    values = tuple(subentry.data.get(k) for k in (CONF_YAK_PHONE_PUSH_TOKEN, DIRECT, SECRET, ALERT))
    return sha256(repr(values).encode()).digest()


class Phone:
    """Track only non-sensitive metadata for the last completed attempt."""

    def __init__(self, subentry: ConfigSubentry, relay: Delivery) -> None:
        self.subentry = subentry
        self.relay = relay
        self.relay.on_result = self._record
        self._credential = fingerprint(subentry)
        self.last: Result | None = None
        self.errors = 0
        self.listeners: set[Callable[[], None]] = set()

    def matches(self, subentry: ConfigSubentry) -> bool:
        """Config subentry data may be mutated in place by Home Assistant."""
        return self._credential == fingerprint(subentry)

    @property
    def id(self) -> str:
        return self.subentry.subentry_id

    async def send(self, payload: dict[str, str]) -> None:
        if not self.matches(self.subentry):
            raise HomeAssistantError("Phone configuration changed. Retry after reload.")
        result = await self.relay.send(self.subentry.data[CONF_YAK_PHONE_PUSH_TOKEN], payload)
        if result.status != "accepted":
            raise HomeAssistantError(f"Yak {self.relay.label} delivery failed ({result.status})")

    def _record(self, result: Result) -> None:
        """Update diagnostics once per HTTP request, regardless of waiter count."""
        self.last = result
        failed = result.status != "accepted"
        if failed:
            self.errors += 1
        for update in tuple(self.listeners):
            try:
                update()
            except Exception:
                # A diagnostics failure must never affect delivery or disclose app data.
                _LOGGER.warning("Unable to refresh a delivery sensor")

    def diagnostics(self) -> dict[str, Any]:
        return {
            "last_push": self.last.time.isoformat() if self.last else None,
            "status": self.last.status if self.last else None,
            "latency_ms": self.last.latency if self.last else None,
            "errors": self.errors,
        }


class PhoneEntity(Entity):
    """Use the subentry identifier across renames and token rotations."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, phone: Phone, key: str) -> None:
        self.phone = phone
        self._attr_unique_id = f"{phone.id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, phone.id)},
            name=phone.subentry.title,
            manufacturer="Yak Phone",
            model=phone.relay.label,
        )
