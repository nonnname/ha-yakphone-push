"""Handle explicit device targets without a dependency on a SIP server."""

import asyncio

import probatio as vol
from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_DEVICE_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError, Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .api import call_payload
from .const import DOMAIN

SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [str], vol.Length(min=1)),
        vol.Required("caller_uri"): str,
        vol.Optional("caller_name", default=""): cv.string,
        vol.Optional("call_id"): cv.string,
    }
)


@callback
def register_actions(hass: HomeAssistant) -> None:
    async def incoming_call(call: ServiceCall) -> None:
        data = call.data
        try:
            payload = call_payload(data["caller_uri"], data["caller_name"], data.get("call_id"))
        except ValueError:
            raise ServiceValidationError("Invalid SIP URI, caller name or call ID") from None

        user = None
        if call.context.user_id:
            user = await hass.auth.async_get_user(call.context.user_id)
            if user is None:
                raise Unauthorized(context=call.context)
        phones = {
            key: phone
            for entry in hass.config_entries.async_entries(DOMAIN)
            if entry.state is ConfigEntryState.LOADED
            for key, phone in entry.runtime_data.items()
        }
        selected = {}
        targets = dict.fromkeys(data[ATTR_DEVICE_ID])
        unavailable = 0
        for device_id in targets:
            device = dr.async_get(hass).async_get(device_id)
            if not device or device.disabled_by:
                unavailable += 1
                continue
            if (
                user
                and not user.is_admin
                and not any(
                    entity.platform == DOMAIN
                    and entity.domain == "notify"
                    and user.permissions.check_entity(entity.entity_id, POLICY_CONTROL)
                    for entity in er.async_entries_for_device(er.async_get(hass), device_id)
                )
            ):
                raise Unauthorized(context=call.context)
            key = next((key for domain, key in device.identifiers if domain == DOMAIN), None)
            if key not in phones:
                unavailable += 1
                continue
            selected[key] = phones[key]

        results = await asyncio.gather(
            *(phone.send(payload) for phone in selected.values()), return_exceptions=True
        )
        failures = unavailable + sum(isinstance(result, BaseException) for result in results)
        if failures:
            raise HomeAssistantError(f"Yak push failed for {failures} of {len(targets)} phones")

    hass.services.async_register(DOMAIN, "incoming_call", incoming_call, schema=SCHEMA)
