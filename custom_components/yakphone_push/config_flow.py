"""Enroll a first phone, then add or reconfigure phones as subentries."""

import probatio as vol
from homeassistant.config_entries import ConfigFlow, ConfigSubentryFlow
from homeassistant.const import CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .api import normalize_token, validate_field
from .const import CONF_YAK_PHONE_PUSH_TOKEN as TOKEN
from .const import DEFAULT_SENDER, DOMAIN, NAME, PHONE, SENDER


def phone_schema(current=None):
    password = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
    sender = DEFAULT_SENDER
    if current:
        try:
            sender = validate_field(current.data[SENDER], 1024, uri=True)
        except ValueError:
            # Never render an old address that might contain credentials.
            sender = ""
    marker = vol.Optional if current else vol.Required
    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=current.title if current else ""): str,
            marker(vol.Secret(TOKEN)): password,
            vol.Required(SENDER, default=sender): str,
        }
    )


def parse_phone(values, phones=(), current=None):
    title = values[CONF_NAME].strip()
    if not title:
        raise ValueError("invalid_name")
    raw = values.get(TOKEN, "")
    token = current.data[TOKEN] if current and not raw.strip() else normalize_token(raw)
    if any(p is not current and p.data[TOKEN] == token for p in phones):
        raise ValueError("duplicate_token")
    sender = validate_field(values[SENDER].strip(), 1024, uri=True)
    return title, {TOKEN: token, SENDER: sender}


class YakFlow(ConfigFlow, domain=DOMAIN):
    """Create one integration with its first device."""

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry):
        return {PHONE: PhoneFlow}

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        errors = {}
        if user_input is not None:
            try:
                title, data = parse_phone(user_input)
            except ValueError as exc:
                errors["base"] = str(exc)
            else:
                return self.async_create_entry(
                    title=NAME,
                    data={},
                    subentries=[
                        {"subentry_type": PHONE, "title": title, "data": data, "unique_id": None}
                    ],
                )
        return self.async_show_form(step_id="user", data_schema=phone_schema(), errors=errors)


class PhoneFlow(ConfigSubentryFlow):
    """Keep the original subentry ID when replacing a token."""

    async def async_step_user(self, user_input=None):
        return self._phone(user_input)

    async def async_step_reconfigure(self, user_input=None):
        return self._phone(user_input, self._get_reconfigure_subentry())

    @callback
    def _phone(self, user_input, current=None):
        entry = self._get_entry()
        errors = {}
        if user_input is not None:
            try:
                title, data = parse_phone(user_input, entry.subentries.values(), current)
            except ValueError as exc:
                errors["base"] = str(exc)
            else:
                if current:
                    return self.async_update_and_abort(entry, current, title=title, data=data)
                return self.async_create_entry(title=title, data=data)
        return self.async_show_form(
            step_id="reconfigure" if current else "user",
            data_schema=phone_schema(current),
            errors=errors,
        )
