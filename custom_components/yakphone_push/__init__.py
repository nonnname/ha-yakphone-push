"""Yak Phone Push for Home Assistant."""

import asyncio

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import Relay
from .apns import Direct, close_provider, get_provider
from .const import ALERT, DIRECT, DOMAIN, PHONE, SECRET
from .phone import Phone
from .services import register_actions

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = (Platform.NOTIFY, Platform.BUTTON, Platform.SENSOR)
type YakEntry = ConfigEntry[dict[str, Phone]]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    hass.data[DOMAIN] = {"reload_lock": asyncio.Lock()}

    async def stop(event):
        await close_provider(hass)

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stop)
    register_actions(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: YakEntry) -> bool:
    session = async_get_clientsession(hass)
    previous = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    entry.runtime_data = {}
    subs = list(entry.get_subentries_of_type(PHONE))
    provider = None
    if any(s.data.get(DIRECT) for s in subs):
        try:
            provider = await get_provider(hass)
        except OSError, ValueError:
            # Fail closed for direct devices while keeping relay phones available.
            pass
    else:
        await close_provider(hass)
    for sub in subs:
        phone = previous.get(sub.subentry_id)
        if phone is None or not phone.matches(sub):
            transport = (
                Direct(provider, sub.data[SECRET], sub.data.get(ALERT, ""))
                if sub.data.get(DIRECT)
                else Relay(session)
            )
            phone = Phone(sub, transport)
        else:
            phone.subentry = sub
            if isinstance(phone.relay, Direct):
                phone.relay.provider = provider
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
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if ok and entry.entry_id not in hass.data[DOMAIN]:
        await close_provider(hass)
    return ok
