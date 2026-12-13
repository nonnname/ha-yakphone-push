"""Event-driven delivery sensors."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.const import EntityCategory, UnitOfTime

from .phone import PhoneEntity

SENSORS = (
    SensorEntityDescription(
        key="last_push", translation_key="last_push", device_class=SensorDeviceClass.TIMESTAMP
    ),
    SensorEntityDescription(key="status", translation_key="status"),
    SensorEntityDescription(
        key="latency",
        translation_key="latency",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MILLISECONDS,
    ),
    SensorEntityDescription(key="errors", translation_key="errors"),
)


async def async_setup_entry(hass, entry, async_add_entities):
    for phone in entry.runtime_data.values():
        async_add_entities(
            [DeliverySensor(phone, desc) for desc in SENSORS], config_subentry_id=phone.id
        )


class DeliverySensor(PhoneEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, phone, description):
        super().__init__(phone, description.key)
        self.entity_description = description

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.phone.listeners.add(self.async_write_ha_state)
        self.async_on_remove(lambda: self.phone.listeners.discard(self.async_write_ha_state))

    @property
    def native_value(self):
        key = self.entity_description.key
        if key == "errors":
            return self.phone.errors
        if not (last := self.phone.last):
            return None
        return {"last_push": last.time, "status": last.status, "latency": last.latency}[key]
