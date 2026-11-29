"""Calendar entities that can create, edit and delete CalDAV events.

Reading and the "next event" state reuse Home Assistant's own CalDAV code, so
events look exactly as they do in the core integration. Writing works on the
stored iCalendar object, so properties other apps added (alarms, Apple travel
time, attendees) are kept.
"""
from __future__ import annotations

from datetime import datetime
import logging
from typing import Any, override

from caldav.collection import Calendar as DavCalendar
from caldav.lib.error import DAVError, NotFoundError
from caldav.lib.http_sync import requests as caldav_requests

from homeassistant.components.caldav.api import async_get_calendars
from homeassistant.components.caldav.calendar import WebDavCalendarEntity
from homeassistant.components.caldav.coordinator import CalDavUpdateCoordinator
from homeassistant.components.calendar import ENTITY_ID_FORMAT, CalendarEntityFeature, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import async_generate_entity_id
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import EditableCalDavConfigEntry
from .const import DAYS
from .ics_edit import EditError, delete_event, update_event

_LOGGER = logging.getLogger(__name__)
_ERRORS = (caldav_requests.exceptions.ConnectionError, caldav_requests.exceptions.Timeout, DAVError)


class EditableCoordinator(CalDavUpdateCoordinator):
    """Core coordinator that also remembers where each event is stored."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.hrefs: dict[str, str] = {}
        search = self.calendar.search

        def recording_search(*a: Any, **k: Any):
            found = search(*a, **k)
            for obj in found or []:
                try:
                    uid = str(obj.vobject_instance.vevent.uid.value)
                except AttributeError:
                    continue
                if obj.url is not None:
                    self.hrefs[uid] = str(obj.url)
            return found

        self.calendar.search = recording_search


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EditableCalDavConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    calendars = await async_get_calendars(hass, entry.runtime_data, "VEVENT")
    async_add_entities(
        [
            EditableCalDavEntity(
                name,
                async_generate_entity_id(ENTITY_ID_FORMAT, f"editable {name}", hass=hass),
                EditableCoordinator(
                    hass, entry, calendar=calendar, calendar_name=name,
                    days=DAYS, include_all_day=True, search=None,
                ),
                unique_id=f"{entry.entry_id}-{calendar.id}",
            )
            for calendar, name in calendars
            if name
        ],
        True,
    )


class EditableCalDavEntity(WebDavCalendarEntity):
    """A CalDAV calendar with full create / update / delete support."""

    coordinator: EditableCoordinator
    _attr_supported_features = (
        CalendarEntityFeature.CREATE_EVENT
        | CalendarEntityFeature.UPDATE_EVENT
        | CalendarEntityFeature.DELETE_EVENT
    )

    # ------------------------------------------------------------ helpers
    def _find(self, uid: str):
        cal: DavCalendar = self.coordinator.calendar
        href = self.coordinator.hrefs.get(uid)
        if href:
            try:
                return cal.event_by_url(href)
            except NotFoundError:
                self.coordinator.hrefs.pop(uid, None)
        try:
            return cal.get_event_by_uid(uid)
        except NotFoundError as err:
            raise HomeAssistantError(f"Event {uid} was not found on the server") from err

    def _write(self, obj, new_data: str | None, extra: str | None) -> None:
        if new_data is None:
            obj.delete()
            self.coordinator.hrefs = {u: h for u, h in self.coordinator.hrefs.items() if h != str(obj.url)}
        else:
            obj.data = new_data
            # The edit already set SEQUENCE and holds every component of the object.
            obj.save(increase_seqno=False, only_this_recurrence=False)
        if extra is not None:
            self.coordinator.calendar.add_event(ical=extra, increase_seqno=False)

    def _do_update(self, uid, event, recurrence_id, recurrence_range) -> None:
        obj = self._find(uid)
        new_data, extra = update_event(obj.data, uid, event, recurrence_id, recurrence_range)
        self._write(obj, new_data, extra)

    def _do_delete(self, uid, recurrence_id, recurrence_range) -> None:
        obj = self._find(uid)
        self._write(obj, delete_event(obj.data, uid, recurrence_id, recurrence_range), None)

    async def _run(self, func, *args) -> None:
        try:
            await self.hass.async_add_executor_job(func, *args)
        except EditError as err:
            raise HomeAssistantError(f"Can't change that event: {err}") from err
        except _ERRORS as err:
            raise HomeAssistantError(f"CalDAV error: {err}") from err
        await self.coordinator.async_request_refresh()

    # ------------------------------------------------------------ calendar API
    @override
    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        return await self.coordinator.async_get_events(hass, start_date, end_date)

    @override
    async def async_create_event(self, **kwargs: Any) -> None:
        await super().async_create_event(**kwargs)
        await self.coordinator.async_request_refresh()

    @override
    async def async_update_event(
        self,
        uid: str,
        event: dict[str, Any],
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        _LOGGER.debug("Update %s (%s %s): %s", uid, recurrence_id, recurrence_range, event)
        await self._run(self._do_update, uid, event, recurrence_id, recurrence_range)

    @override
    async def async_delete_event(
        self,
        uid: str,
        recurrence_id: str | None = None,
        recurrence_range: str | None = None,
    ) -> None:
        _LOGGER.debug("Delete %s (%s %s)", uid, recurrence_id, recurrence_range)
        await self._run(self._do_delete, uid, recurrence_id, recurrence_range)
