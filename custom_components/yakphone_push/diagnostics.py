"""Allowlist delivery metadata without exporting phone names or credentials."""


async def async_get_config_entry_diagnostics(hass, entry):
    return {"phones": [phone.diagnostics() for phone in entry.runtime_data.values()]}
