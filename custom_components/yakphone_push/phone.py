"""Shared state for the entities belonging to one phone."""

from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .api import Relay, Result
from .const import CONF_YAK_PHONE_PUSH_TOKEN, DOMAIN


class Phone:
    """Track only non-sensitive metadata for the last completed attempt."""

    def __init__(self, subentry: ConfigSubentry, relay: Relay) -> None:
        self.subentry = subentry
        self.relay = relay
        self.last: Result | None = None
        self.errors = 0
        self.listeners: set[Callable[[], None]] = set()

    @property
    def id(self) -> str:
        return self.subentry.subentry_id

    async def send(self, payload: dict[str, str]) -> None:
        result = await self.relay.send(self.subentry.data[CONF_YAK_PHONE_PUSH_TOKEN], payload)
        if result is None:
            return
        self.last = result
        failed = result.status != "accepted"
        if failed:
            self.errors += 1
        for update in tuple(self.listeners):
            update()
        if failed:
            raise HomeAssistantError(f"Yak Managed Relay delivery failed ({result.status})")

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
            model="Managed Relay",
        )
