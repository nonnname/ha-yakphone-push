"""Integration smoke test using an isolated Home Assistant registry."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import probatio
from homeassistant import auth, bootstrap, config_entries, loader
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.components.blueprint.schemas import BLUEPRINT_SCHEMA
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.script import Script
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
        await ring()
        assert session.post.call_count == 1
        assert entry.runtime_data[phone.id].last.status == "accepted"
        before = session.post.call_count
        other = next(k for k in entry.subentries if k != phone.id)
        hass.config_entries.async_update_subentry(entry, entry.subentries[other], title="Renamed")
        hass.config_entries.async_update_subentry(
            entry, entry.subentries[phone.id], title="New name"
        )
        await hass.async_block_till_done()
        await ring()
        assert session.post.call_count == before
        assert entry.runtime_data[phone.id] is phone
        data["call_id"] = "pair"
        second_device = dr.async_get(hass).async_get_device_by_identifier(
            (DOMAIN, next(k for k in entry.subentries if k != phone.id)), entry.entry_id
        )
        await check_permissions_and_disabled(hass, device, second_device, session, monkeypatch)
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
        data["call_id"] = "first"
        await ring()
        assert session.post.call_args.kwargs["json"]["token"] == "c" * 64
        data["call_id"] = "second"
        await ring()
        assert session.post.call_args.kwargs["json"]["token"] == "c" * 64
        other = next(k for k in entry.subentries if k != phone.id)
        before = session.post.call_count
        hass.config_entries.async_remove_subentry(entry, other)
        await hass.async_block_till_done()
        assert len(hass.states.async_all("notify")) == 1
        await ring()
        assert session.post.call_count == before
        assert session.post.call_args.kwargs["json"]["call_id"] == "second"
        assert entry.runtime_data[phone.id].last.status == "accepted"
        for index, ids in enumerate(([device.id, second_device.id], [second_device.id, device.id])):
            before = session.post.call_count
            with pytest.raises(HomeAssistantError, match="1 of 2"):
                await hass.services.async_call(
                    DOMAIN,
                    "incoming_call",
                    {**data, "call_id": f"after-removal-{index}"},
                    target={"device_id": ids},
                    blocking=True,
                )
            assert session.post.call_count == before + 1
            assert session.post.call_args.kwargs["json"]["token"] == "c" * 64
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
        import base64

        provider = AsyncMock()
        provider.post.return_value = "accepted"
        load_signer = MagicMock(side_effect=[FileNotFoundError(), provider, FileNotFoundError()])
        monkeypatch.setattr("custom_components.yakphone_push.apns.AppleProvider.load", load_signer)

        async def change(direct):
            edit = await subs.async_init(
                handler, context={"source": "reconfigure", "subentry_id": phone.id}
            )
            values = {**form("Changed", "c"), "direct_apns": direct}
            if direct:
                values["push_secret"] = base64.b64encode(bytes(32)).decode()
            await subs.async_configure(edit["flow_id"], values)
            await hass.async_block_till_done()

        before = session.post.call_count
        await change(True)
        with pytest.raises(HomeAssistantError, match="1 of 1"):
            await ring()
        direct_phone = entry.runtime_data[phone.id]
        assert direct_phone.last.status == "signer_unavailable"
        hass.config_entries.async_update_subentry(
            entry, entry.subentries[phone.id], title="Reload direct phone"
        )
        await hass.async_block_till_done()
        assert entry.runtime_data[phone.id] is direct_phone
        await ring()
        provider.post.assert_awaited_once()
        assert session.post.call_count == before
        await change(False)
        provider.close.assert_awaited_once()
        await ring()
        assert session.post.call_count == before + 1
        await change(True)
        with pytest.raises(HomeAssistantError, match="1 of 1"):
            await ring()
        assert entry.runtime_data[phone.id].last.status == "signer_unavailable"
        assert load_signer.call_count == 3
        provider.post.assert_awaited_once()
        await change(False)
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
    for caller, number, cid in (
        ("100", None, "1234"),
        ("Front Door", "100", "123.00"),
        ("+123456", None, "123.0"),
        ("None", None, "None"),
        ("Front Door", None, "display-only"),
        ("O'Neil", "a@b", "punctuation"),
    ):
        scope = {
            "trigger": {"call": {"caller": caller, "caller_number": number, "call_id": cid}},
            **config["variables"],
        }
        before = session.post.call_count
        await script.async_run(scope, Context())
        assert session.post.call_count == before + 1
        sent = session.post.call_args.kwargs["json"]
        assert sent["caller_name"] == caller
        expected = {"None": "anonymous", "display-only": "anonymous", "punctuation": "a%40b"}.get(
            cid, number or caller
        )
        assert sent["caller_uri"] == "sip:" + expected + "@example.invalid"
        assert sent["call_id"] == cid


async def check_permissions_and_disabled(hass, first, second, session, monkeypatch):
    import pytest
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers import entity_registry as er

    orders = ([first.id, second.id], [second.id, first.id])
    granted = {e.entity_id for e in er.async_entries_for_device(er.async_get(hass), first.id)}
    user = MagicMock(is_admin=False)
    user.permissions.check_entity.side_effect = lambda name, _: name in granted

    async def send(ids, cid, context=None):
        await hass.services.async_call(
            DOMAIN,
            "incoming_call",
            {"caller_uri": "sip:test@example.invalid", "call_id": cid},
            target={"device_id": ids},
            blocking=True,
            context=context,
        )

    before = session.post.call_count
    registry = dr.async_get(hass)
    stale = registry.async_get_or_create(
        config_entry_id=first.config_entry_id,
        identifiers={(DOMAIN, "stale-phone")},
    )
    with monkeypatch.context() as patch:
        patch.setattr(type(hass.auth), "async_get_user", AsyncMock(return_value=user))
        for ids in orders:
            with pytest.raises(Unauthorized):
                await send(ids, "unauthorized", Context(user_id="test-user"))
        assert session.post.call_count == before
        with pytest.raises(HomeAssistantError, match="1 of 2"):
            await send([stale.id, first.id], "stale", Context(user_id="test-user"))
        assert session.post.call_count == before + 1
        assert session.post.call_args.kwargs["json"]["token"] == "a" * 64
    before = session.post.call_count
    registry.async_update_device(second.id, disabled_by=dr.DeviceEntryDisabler.USER)
    try:
        for i, ids in enumerate(orders):
            with pytest.raises(HomeAssistantError, match="1 of 2"):
                await send(ids, f"disabled-{i}")
            assert session.post.call_count == before + i + 1
            assert session.post.call_args.kwargs["json"]["token"] == "a" * 64
    finally:
        registry.async_update_device(second.id, disabled_by=None)
        await hass.async_block_till_done()
