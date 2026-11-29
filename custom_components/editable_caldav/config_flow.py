"""Config flow: pick one of the existing CalDAV accounts."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.helpers.selector import SelectOptionDict, SelectSelector, SelectSelectorConfig

from .const import CONF_SOURCE_ENTRY, CORE_DOMAIN, DOMAIN


class EditableCalDavConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def _schema(self, default: str | None = None) -> vol.Schema | None:
        options = [
            SelectOptionDict(value=e.entry_id, label=e.title)
            for e in self.hass.config_entries.async_entries(CORE_DOMAIN)
        ]
        if not options:
            return None
        key = vol.Required(CONF_SOURCE_ENTRY, default=default or options[0]["value"])
        return vol.Schema({key: SelectSelector(SelectSelectorConfig(options=options))})

    def _title(self, entry_id: str) -> str:
        source = self.hass.config_entries.async_get_entry(entry_id)
        return f"{source.title if source else 'CalDAV'} (editable)"

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        schema = self._schema()
        if schema is None:
            return self.async_abort(reason="no_caldav")
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_SOURCE_ENTRY])
            self._abort_if_unique_id_configured()
            return self.async_create_entry(title=self._title(user_input[CONF_SOURCE_ENTRY]), data=user_input)
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        entry = self._get_reconfigure_entry()
        schema = self._schema(entry.data.get(CONF_SOURCE_ENTRY))
        if schema is None:
            return self.async_abort(reason="no_caldav")
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_SOURCE_ENTRY])
            return self.async_update_reload_and_abort(
                entry, unique_id=user_input[CONF_SOURCE_ENTRY],
                title=self._title(user_input[CONF_SOURCE_ENTRY]), data=user_input,
            )
        return self.async_show_form(step_id="reconfigure", data_schema=schema)
