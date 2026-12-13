"""Send ordinary notifications through Yak Managed Relay."""

from homeassistant.components.notify import NotifyEntity, NotifyEntityFeature
from homeassistant.exceptions import ServiceValidationError

from .api import message_payload
from .const import SENDER
from .phone import PhoneEntity


async def async_setup_entry(hass, entry, async_add_entities):
    for phone in entry.runtime_data.values():
        async_add_entities([YakNotify(phone, "notify")], config_subentry_id=phone.id)


class YakNotify(PhoneEntity, NotifyEntity):
    _attr_name = None
    _attr_supported_features = NotifyEntityFeature.TITLE

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        try:
            payload = message_payload(self.phone.subentry.data[SENDER], message, title)
        except ValueError:
            raise ServiceValidationError("Invalid message or title") from None
        await self.phone.send(payload)
