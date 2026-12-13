"""Send a real test push only on explicit request."""

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory

from .api import call_payload
from .const import SENDER
from .phone import PhoneEntity


async def async_setup_entry(hass, entry, async_add_entities):
    for phone in entry.runtime_data.values():
        async_add_entities([TestCall(phone, "test_call")], config_subentry_id=phone.id)


class TestCall(PhoneEntity, ButtonEntity):
    _attr_translation_key = "test_call"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:phone-ring"

    async def async_press(self) -> None:
        await self.phone.send(call_payload(self.phone.subentry.data[SENDER], "Test call"))
