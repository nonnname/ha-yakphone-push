"""Integration smoke test using an isolated Home Assistant registry."""

from pathlib import Path
from unittest.mock import MagicMock

import probatio
from homeassistant import auth, bootstrap, config_entries, loader
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.script import Script
from homeassistant.helpers.template import Template
from homeassistant.util.yaml import load_yaml

from custom_components.yakphone_push.const import CONF_YAK_PHONE_PUSH_TOKEN, DOMAIN, SENDER
from custom_components.yakphone_push.diagnostics import async_get_config_entry_diagnostics


def form(name, digit):
    return {"name": name, CONF_YAK_PHONE_PUSH_TOKEN: digit * 64, SENDER: "sip:test@example.invalid"}


async def test_lifecycle(tmp_path, monkeypatch):
    session = MagicMock()
    session.post.return_value.__aenter__.return_value.status = 200
    monkeypatch.setattr(
        "custom_components.yakphone_push.async_get_clientsession", lambda _: session
    )
    hass = HomeAssistant(str(tmp_path))
    hass.config.skip_pip = True
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    assert await bootstrap.async_load_base_functionality(hass)
    hass.auth = await auth.auth_manager_from_config(hass, [], [])
    try:
        flows = hass.config_entries.flow
        flow = await flows.async_init(DOMAIN, context={"source": "user"})
        assert flow["type"] == "form"
        result = await flows.async_configure(flow["flow_id"], form("First", "a"))
        assert result["type"] == "create_entry", result["type"]
        entry = result["result"]
        await hass.async_block_till_done()
        assert entry.state is config_entries.ConfigEntryState.LOADED
        phone = next(iter(entry.runtime_data.values()))
        device = dr.async_get(hass).async_get_device_by_identifier(
            (DOMAIN, phone.id), entry.entry_id
        )
        assert device
        assert len(hass.states.async_all("notify")) == 1
        assert len(hass.states.async_all("sensor")) == 4
        session.post.assert_not_called()
        data = {"caller_uri": "sip:hello@example.invalid", "call_id": "first"}

        async def ring():
            await hass.services.async_call(
                DOMAIN, "incoming_call", data, target={"device_id": [device.id]}, blocking=True
            )

        await ring()
        await ring()
        assert session.post.call_count == 1
        assert session.post.call_args.kwargs["json"]["token"] == "a" * 64
        subs = hass.config_entries.subentries
        handler = (entry.entry_id, "phone")
        more = await subs.async_init(handler, context={"source": "user"})
        bad = await subs.async_configure(more["flow_id"], form("Other", "a"))
        assert bad["errors"]["base"] == "duplicate_token"
        await subs.async_configure(more["flow_id"], form("Other", "b"))
        await hass.async_block_till_done()
        assert len(entry.subentries) == 2
        second_device = dr.async_get(hass).async_get_device_by_identifier(
            (DOMAIN, next(k for k in entry.subentries if k != phone.id)), entry.entry_id
        )
        session.post.return_value.__aenter__.return_value.status = 429
        import pytest
        from homeassistant.exceptions import HomeAssistantError

        with pytest.raises(HomeAssistantError, match="2 of 2"):
            await hass.services.async_call(
                DOMAIN,
                "incoming_call",
                data,
                target={"device_id": [device.id, second_device.id]},
                blocking=True,
            )
        session.post.return_value.__aenter__.return_value.status = 200
        await hass.services.async_call(
            DOMAIN,
            "incoming_call",
            data,
            target={"device_id": [device.id, second_device.id]},
            blocking=True,
        )
        assert {c.kwargs["json"]["token"] for c in session.post.call_args_list[-2:]} == {
            "a" * 64,
            "b" * 64,
        }

        def one_failure(*args, **kwargs):
            result = MagicMock()
            result.__aenter__.return_value.status = (
                400 if kwargs["json"]["token"].startswith("a") else 200
            )
            return result

        session.post.side_effect = one_failure
        with pytest.raises(HomeAssistantError, match="1 of 2"):
            await hass.services.async_call(
                DOMAIN,
                "incoming_call",
                {**data, "call_id": "partial"},
                target={"device_id": [device.id, second_device.id]},
                blocking=True,
            )
        session.post.side_effect = None
        diagnostics = await async_get_config_entry_diagnostics(hass, entry)
        assert sorted(item["status"] for item in diagnostics["phones"]) == ["accepted", "rejected"]
        for private in ["a" * 64, "b" * 64, "partial", "example.invalid", "First", "Other"]:
            assert private not in str(diagnostics)
            if private not in ("First", "Other"):
                assert all(private not in str(s) for s in hass.states.async_all("sensor"))
        edit = await subs.async_init(
            handler, context={"source": "reconfigure", "subentry_id": phone.id}
        )
        fields = probatio.to_field_list(edit["data_schema"], custom_serializer=cv.custom_serializer)
        assert "a" * 64 not in str(fields)
        secret = next(f for f in fields if f["name"] == CONF_YAK_PHONE_PUSH_TOKEN)
        assert secret["selector"]["text"]["type"] == "password"
        await subs.async_configure(edit["flow_id"], form("Changed", "c"))
        await hass.async_block_till_done()
        data["call_id"] = "second"
        await ring()
        assert session.post.call_args.kwargs["json"]["token"] == "c" * 64
        other = next(k for k in entry.subentries if k != phone.id)
        hass.config_entries.async_remove_subentry(entry, other)
        await hass.async_block_till_done()
        assert len(hass.states.async_all("notify")) == 1
        await hass.services.async_call(
            "notify",
            "send_message",
            {"message": "Hello 🌍", "title": "Test"},
            target={"device_id": device.id},
            blocking=True,
        )
        sent = session.post.call_args.kwargs["json"]
        assert sent["type"] == "message" and sent["message_body"] == "Hello 🌍"
        await hass.services.async_call(
            "button",
            "press",
            {},
            target={"entity_id": hass.states.async_all("button")[0].entity_id},
            blocking=True,
        )
        assert session.post.call_args.kwargs["json"]["caller_name"] == "Test call"
        await run_blueprint(hass, device.id, session)
        await hass.config_entries.async_unload(entry.entry_id)
        assert all(x.state == "unavailable" for x in hass.states.async_all("notify"))
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is config_entries.ConfigEntryState.LOADED
        assert (
            dr.async_get(hass).async_get_device_by_identifier((DOMAIN, phone.id), entry.entry_id).id
            == device.id
        )
    finally:
        await hass.async_stop(force=True)


async def run_blueprint(hass, device_id, session):
    path = Path("blueprints/automation/voip_stack_incoming_call.yaml")
    raw = await hass.async_add_executor_job(load_yaml, str(path))
    blueprint = Blueprint(raw, expected_domain="automation", schema=BLUEPRINT_SCHEMA)
    inputs = BlueprintInputs(
        blueprint,
        {
            "use_blueprint": {
                "input": {
                    "account": "device_1",
                    "phones": [device_id],
                    "sip_domain": "example.invalid",
                }
            }
        },
    )
    inputs.validate()
    config = inputs.async_substitute()
    assert config["triggers"] == [
        {"trigger": "voip_stack.call_received", "options": {"destination_account": "device_1"}}
    ]
    script = Script(hass, cv.SCRIPT_SCHEMA(config["actions"]), "Yak test", "automation")
    for caller, cid in (("100", "1234"), ("Front Door", "other")):
        scope = {"trigger": {"call": {"caller": caller, "call_id": cid}}}
        scope["caller"] = Template(config["variables"]["caller"], hass).async_render(scope)
        scope["sip_domain"] = config["variables"]["sip_domain"]
        await script.async_run(scope, Context())
        sent = session.post.call_args.kwargs["json"]
        assert sent["caller_name"] == caller
        assert sent["caller_uri"] == "sip:" + caller.replace(" ", "%20") + "@example.invalid"
        assert sent["call_id"] == cid
