"""Run a Blueprint automation on the HA event bus with an isolated SIP event source."""

import asyncio
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from homeassistant import auth, bootstrap, config_entries, loader
from homeassistant.core import CoreState, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import trigger
from homeassistant.setup import async_setup_component

from custom_components.yakphone_push.const import CONF_YAK_PHONE_PUSH_TOKEN, DOMAIN, SENDER


class TestSource(trigger.Trigger):
    """Minimal equivalent of an offered-account trigger for standalone CI."""

    __test__ = False

    @classmethod
    async def async_validate_config(cls, hass, config):
        assert config["options"] == {"destination_account": "account_device"}
        return config

    def __init__(self, hass, config):
        super().__init__(hass, config)
        self.destination = config.options["destination_account"]

    async def async_attach_runner(self, run_action, did_not_trigger=None):
        @callback
        def offered(event):
            if (
                event.data.get("event_type") == "account_offered"
                and event.data.get("dest_account_username") == "recipient"
                and self.destination == "account_device"
            ):
                run_action({"call": dict(event.data)}, "Test offer", event.context)

        return self._hass.bus.async_listen("voip_stack.call_event", offered)


def load_source(monkeypatch, real):
    if not real:
        return TestSource
    import custom_components

    path = Path(os.environ["VOIP_STACK_ROOT"]) / "custom_components"
    monkeypatch.setattr(custom_components, "__path__", [*custom_components.__path__, str(path)])
    from custom_components.voip_stack import trigger as source

    registry = MagicMock()
    registry.get_session.return_value = None
    registry.event_context.return_value = None
    registry.is_generation_current.return_value = False
    monkeypatch.setattr(source, "registration_data", lambda hass: MagicMock())
    monkeypatch.setattr(source, "call_registry", lambda hass: registry)
    return source.VoipCallTrigger


def add_account(hass):
    """Use a real registry device, SIP account subentry and in-memory registrar."""
    from types import MappingProxyType

    from custom_components.voip_stack.drivers.sip.sip_registrar import SipAccount, SipRegistrar
    from custom_components.voip_stack.drivers.sip.sip_registration_policy import (
        RegistrarPolicy,
        registrar_policy_defaults,
    )

    entry = config_entries.ConfigEntry(
        domain="voip_stack",
        title="Test PBX",
        data={},
        options={},
        source="user",
        version=1,
        minor_version=1,
        unique_id=None,
        discovery_keys=MappingProxyType({}),
        subentries_data=[
            {
                "subentry_type": "phone",
                "unique_id": None,
                "title": "Test destination",
                "data": {"username": "recipient"},
            }
        ],
    )
    hass.config_entries._entries[entry.entry_id] = entry
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        config_subentry_id=next(iter(entry.subentries)),
        identifiers={("voip_stack", "recipient")},
        model="SIP account",
        name="Test destination",
    )
    registrar = SipRegistrar(
        enabled=True,
        accounts=[SipAccount("recipient", "Recipient", "")],
        local_ip="127.0.0.1",
        local_sip_port=5060,
        policy=RegistrarPolicy.from_mapping(registrar_policy_defaults()),
    )
    return device.id, registrar


def set_registration(registrar, registered):
    from time import time

    from custom_components.voip_stack.drivers.sip.sip_registrar import SipRegistration

    if registered:
        registrar.registrations["recipient"] = SipRegistration(
            "recipient", "sip:recipient@127.0.0.1:5062", "127.0.0.1", 5062, "UDP", time() + 300
        )
    assert bool(registrar.registered_contacts("recipient")) is registered


@pytest.mark.parametrize("real", [False, True] if os.getenv("VOIP_STACK_ROOT") else [False])
async def test_offers(tmp_path, monkeypatch, real):
    source = load_source(monkeypatch, real)

    async def get_triggers(hass):
        return {"call_received": source}

    original = trigger._async_get_trigger_platform

    async def platform(hass, key):
        if key == "voip_stack.call_received":
            return "voip_stack", SimpleNamespace(async_get_triggers=get_triggers)
        return await original(hass, key)

    monkeypatch.setattr(trigger, "_async_get_trigger_platform", platform)
    session = MagicMock()
    session.post.return_value.__aenter__.return_value.status = 200
    monkeypatch.setattr(
        "custom_components.yakphone_push.async_get_clientsession", lambda _: session
    )
    bp = Path("blueprints/automation/voip_stack_incoming_call.yaml")
    installed = tmp_path / "blueprints" / "automation" / "yakphone_push" / bp.name
    installed.parent.mkdir(parents=True)
    await asyncio.to_thread(shutil.copyfile, bp, installed)
    hass = HomeAssistant(str(tmp_path))
    hass.config.skip_pip = True
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    assert await bootstrap.async_load_base_functionality(hass)
    hass.auth = await auth.auth_manager_from_config(hass, [], [])
    try:
        flows = hass.config_entries.flow
        flow = await flows.async_init(DOMAIN, context={"source": "user"})
        result = await flows.async_configure(
            flow["flow_id"],
            {
                "name": "Test phone",
                CONF_YAK_PHONE_PUSH_TOKEN: "a" * 64,
                SENDER: "sip:test@example.invalid",
            },
        )
        entry = result["result"]
        await hass.async_block_till_done()
        key = next(iter(entry.runtime_data))
        device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, key), entry.entry_id)
        account, registrar = add_account(hass) if real else ("account_device", None)
        cfg = {
            "automation": [
                {
                    "alias": "Test call routing",
                    "id": "test_call_routing",
                    "use_blueprint": {
                        "path": f"yakphone_push/{bp.name}",
                        "input": {
                            "account": account,
                            "phones": [device.id],
                            "sip_domain": "example.invalid",
                        },
                    },
                }
            ]
        }
        hass.state = CoreState.running
        assert await async_setup_component(hass, "automation", cfg)
        await hass.async_block_till_done()
        assert hass.states.is_state("automation.test_call_routing", "on")

        async def offer(cid, dest="recipient", **extra):
            hass.bus.async_fire(
                "voip_stack.call_event",
                {
                    "call_id": cid,
                    "generation": 1,
                    "event_type": "account_offered",
                    "dest_account_username": dest,
                    "caller": "Front Door",
                    "caller_number": "100",
                    **extra,
                },
            )
            await hass.async_block_till_done()

        await offer("other", "different")
        await offer("")
        await offer("ignored", event_type="ended")
        session.post.assert_not_called()
        for count, cid in enumerate(["123.00", "123.0"], 1):
            if real:
                set_registration(registrar, count == 2)
            hass.states.async_set("sensor.voip_stack_pbx_registered_sip_contacts", str(count - 1))
            await offer(cid)
            await offer(cid)
            assert session.post.call_count == count
            sent = session.post.call_args.kwargs["json"]
            assert sent["call_id"] == cid
            assert sent["caller_name"] == "Front Door"
            assert sent["caller_uri"] == "sip:100@example.invalid"
        await offer("account", caller_number="", source_account_username="reception")
        assert (
            session.post.call_args.kwargs["json"]["caller_uri"] == "sip:reception@example.invalid"
        )
        await offer("numeric-name", caller_number="", caller="123", caller_name="123")
        assert (
            session.post.call_args.kwargs["json"]["caller_uri"] == "sip:anonymous@example.invalid"
        )
        await offer("anonymous", caller_number="", caller="")
        sent = session.post.call_args.kwargs["json"]
        assert sent["caller_uri"] == "sip:anonymous@example.invalid"
        assert sent["caller_name"] == "Anonymous"
    finally:
        await hass.async_stop(force=True)
