"""Editable CalDAV: calendars from an existing CalDAV account, with edit and delete.

The account (URL, username, password) is not stored here. Each setup reads it
from the chosen core CalDAV integration entry, so changing the password there
is all that is ever needed.
"""
from __future__ import annotations

from caldav.davclient import DAVClient
from caldav.lib.error import AuthorizationError, DAVError
from caldav.lib.http_sync import requests as caldav_requests

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_URL, CONF_USERNAME, CONF_VERIFY_SSL, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryError, ConfigEntryNotReady

from .const import CONF_SOURCE_ENTRY, CORE_DOMAIN, TIMEOUT

PLATFORMS = [Platform.CALENDAR]
type EditableCalDavConfigEntry = ConfigEntry[DAVClient]


async def async_setup_entry(hass: HomeAssistant, entry: EditableCalDavConfigEntry) -> bool:
    source = hass.config_entries.async_get_entry(entry.data[CONF_SOURCE_ENTRY])
    if source is None or source.domain != CORE_DOMAIN:
        raise ConfigEntryError("The CalDAV account this uses was removed; reconfigure to pick another")
    data = source.data
    client = DAVClient(
        data[CONF_URL],
        username=data.get(CONF_USERNAME),
        password=data.get(CONF_PASSWORD),
        ssl_verify_cert=data.get(CONF_VERIFY_SSL, True),
        timeout=TIMEOUT,
    )
    try:
        await hass.async_add_executor_job(client.get_principal)
    except AuthorizationError as err:
        if err.reason == "Unauthorized":
            raise ConfigEntryAuthFailed("CalDAV sign-in failed; fix it in the CalDAV integration") from err
        raise ConfigEntryNotReady("CalDAV access denied") from err
    except (caldav_requests.exceptions.ConnectionError, caldav_requests.exceptions.Timeout, DAVError) as err:
        raise ConfigEntryNotReady("CalDAV server unavailable") from err
    entry.runtime_data = client
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EditableCalDavConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
