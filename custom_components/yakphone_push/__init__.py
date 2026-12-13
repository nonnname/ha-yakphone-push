"""Yak Phone Push for Home Assistant."""

import asyncio

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import Relay
from .const import DOMAIN, PHONE
from .phone import Phone
from .services import register_actions

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = (Platform.NOTIFY, Platform.BUTTON, Platform.SENSOR)
type YakEntry = ConfigEntry[dict[str, Phone]]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    hass.data[DOMAIN] = {"reload_lock": asyncio.Lock()}
    register_actions(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: YakEntry) -> bool:
    session = async_get_clientsession(hass)
    previous = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    entry.runtime_data = {}
    for sub in entry.get_subentries_of_type(PHONE):
        phone = previous.get(sub.subentry_id)
        if phone is None or not phone.matches(sub):
            phone = Phone(sub, Relay(session))
        else:
            phone.subentry = sub
        entry.runtime_data[sub.subentry_id] = phone
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: YakEntry) -> None:
    # Retain delivery state only during a subentry-driven reload.
    retained = hass.data[DOMAIN]
    async with retained["reload_lock"]:
        if entry.state is not ConfigEntryState.LOADED:
            return
        retained[entry.entry_id] = entry.runtime_data
        try:
            await hass.config_entries.async_reload(entry.entry_id)
        finally:
            retained.pop(entry.entry_id, None)


async def async_unload_entry(hass: HomeAssistant, entry: YakEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
