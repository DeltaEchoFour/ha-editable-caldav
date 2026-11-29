"""Edit iCalendar data for one CalDAV object: update or delete an event.

Pure functions over iCalendar text, so they can be tested without a server.
A CalDAV object holds one event's master VEVENT (with any RRULE) plus any
override VEVENTs for single occurrences (those carry RECURRENCE-ID).

Home Assistant names an occurrence by its recurrence_id and says how far a
change reaches with recurrence_range:
  * no recurrence_id         -> the whole event / series
  * recurrence_id, no range  -> just that occurrence
  * recurrence_id + THISANDFUTURE -> that occurrence and every later one
"""
from __future__ import annotations

import copy
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
import uuid

from dateutil import parser as dtparser
from dateutil.rrule import rrulestr
from icalendar import Calendar, Event, vRecur

THIS_AND_FUTURE = "THISANDFUTURE"
_REPLACED = ("summary", "dtstart", "dtend", "duration", "description", "location", "rrule")


class EditError(Exception):
    """The edit cannot be applied to this event."""


# ---------------------------------------------------------------- parsing helpers
def parse_recurrence_id(value: str | date | datetime, like: date | datetime) -> date | datetime:
    """Turn Home Assistant's recurrence_id into a date/datetime shaped like the master's DTSTART.

    Home Assistant passes it as text, either in iCalendar form (20261130T060000Z,
    20261130) or as Python's str() of a datetime ("2026-11-30 06:00:00-05:00").
    """
    if isinstance(value, (date, datetime)):
        parsed: date | datetime = value
    else:
        text = str(value).strip()
        if len(text) == 8 and text.isdigit():
            parsed = date(int(text[:4]), int(text[4:6]), int(text[6:]))
        else:
            parsed = dtparser.parse(text)
            if len(text) == 10 and "T" not in text and " " not in text:
                parsed = parsed.date()
    if not isinstance(like, datetime):
        return parsed.date() if isinstance(parsed, datetime) else parsed
    if not isinstance(parsed, datetime):
        parsed = datetime.combine(parsed, like.timetz() if like.tzinfo else like.time())
    if like.tzinfo is None:
        return parsed.replace(tzinfo=None) if parsed.tzinfo else parsed
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=like.tzinfo)
    return parsed.astimezone(like.tzinfo)


def _same_instant(a: date | datetime, b: date | datetime) -> bool:
    if isinstance(a, datetime) != isinstance(b, datetime):
        return False
    if isinstance(a, datetime) and (a.tzinfo is None) != (b.tzinfo is None):
        return a.replace(tzinfo=None) == b.replace(tzinfo=None)
    return a == b


def _split(cal: Calendar, uid: str) -> tuple[Event, list[Event]]:
    events = [c for c in cal.walk("VEVENT") if str(c.get("UID", "")) == uid] or list(cal.walk("VEVENT"))
    masters = [e for e in events if "RECURRENCE-ID" not in e]
    if not masters:
        raise EditError("event has no master component")
    return masters[0], [e for e in events if "RECURRENCE-ID" in e]


def _bump_sequence(comp: Event) -> None:
    comp["SEQUENCE"] = int(comp.get("SEQUENCE", 0)) + 1
    comp.pop("DTSTAMP", None)
    comp.add("DTSTAMP", datetime.now(timezone.utc))
    comp.pop("LAST-MODIFIED", None)
    comp.add("LAST-MODIFIED", datetime.now(timezone.utc))


def _until_before(start: date | datetime) -> date | datetime:
    """UNTIL value that ends a series just before `start` (RFC 5545 3.3.10)."""
    if isinstance(start, datetime):
        moment = start - timedelta(seconds=1)
        return moment.astimezone(timezone.utc) if moment.tzinfo else moment
    return start - timedelta(days=1)


def _end_series_before(master: Event, start: date | datetime) -> None:
    rrule = master.get("RRULE")
    if rrule is None:
        raise EditError("event does not repeat")
    rule = vRecur(dict(rrule))
    rule.pop("COUNT", None)
    rule["UNTIL"] = [_until_before(start)]
    master["RRULE"] = rule


def _apply_fields(comp: Event, data: dict[str, Any], keep_rrule: bool) -> None:
    """Replace the editable fields of a component with Home Assistant's event data."""
    for key in _REPLACED:
        if key == "rrule" and keep_rrule:
            continue
        comp.pop(key.upper(), None)
    comp.add("SUMMARY", data["summary"])
    comp.add("DTSTART", data["dtstart"])
    comp.add("DTEND", data["dtend"])
    if data.get("description"):
        comp.add("DESCRIPTION", data["description"])
    if data.get("location"):
        comp.add("LOCATION", data["location"])
    if not keep_rrule and data.get("rrule"):
        comp.add("RRULE", vRecur.from_ical(data["rrule"]))


def _as_dt(value: date | datetime) -> datetime:
    return value if isinstance(value, datetime) else datetime.combine(value, time())


def _remaining_count(master: Event, rid: date | datetime) -> int | None:
    """For a COUNT series, how many occurrences are left from `rid` on."""
    count = master["RRULE"].get("COUNT")
    if not count:
        return None
    start = master.decoded("DTSTART")
    rule = rrulestr(master["RRULE"].to_ical().decode(), dtstart=_as_dt(start))
    before = 0
    for occurrence in rule:
        if occurrence >= _as_dt(rid):
            break
        before += 1
    return max(int(count[0]) - before, 1)


def _drop_overrides_from(cal: Calendar, overrides: list[Event], rid: date | datetime) -> None:
    """Remove override components for `rid` and every later occurrence."""
    for o in overrides:
        ov = o.decoded("RECURRENCE-ID")
        if isinstance(ov, datetime) != isinstance(rid, datetime):
            continue
        if isinstance(ov, datetime) and (ov.tzinfo is None) != (rid.tzinfo is None):
            ov, cmp = ov.replace(tzinfo=None), rid.replace(tzinfo=None)
        else:
            cmp = rid
        if ov >= cmp and o in cal.subcomponents:
            cal.subcomponents.remove(o)


def _fill_timezones(cal: Calendar) -> None:
    """Add VTIMEZONE definitions for any TZID used (icalendar >= 6.1)."""
    adder = getattr(cal, "add_missing_timezones", None)
    if adder is not None:
        try:
            adder()
        except Exception:  # noqa: BLE001 - a missing VTIMEZONE is tolerated by servers
            pass


def _new_calendar_like(cal: Calendar) -> Calendar:
    out = Calendar()
    for key, value in cal.items():
        out.add(key, value)
    for tz in cal.walk("VTIMEZONE"):
        out.add_component(copy.deepcopy(tz))
    return out


# ---------------------------------------------------------------- public API
def update_event(
    ics: str,
    uid: str,
    data: dict[str, Any],
    recurrence_id: str | None = None,
    recurrence_range: str | None = None,
) -> tuple[str, str | None]:
    """Apply an update. Returns (new data for this object, data for a new object or None).

    A THISANDFUTURE change splits the series: this object keeps the earlier
    occurrences and the returned second calendar starts a new series.
    """
    cal = Calendar.from_ical(ics)
    master, overrides = _split(cal, uid)

    if not recurrence_id:
        # Home Assistant never tells the editor an event repeats, so a missing
        # rrule means "unchanged", not "stop repeating".
        _apply_fields(master, data, keep_rrule=not data.get("rrule"))
        if "RRULE" not in master:
            # No longer repeats: per-occurrence data no longer means anything.
            for o in overrides:
                cal.subcomponents.remove(o)
            master.pop("EXDATE", None)
            master.pop("RDATE", None)
        _bump_sequence(master)
        _fill_timezones(cal)
        return cal.to_ical().decode(), None

    if "RRULE" not in master and "RDATE" not in master:
        return update_event(ics, uid, data)  # not a series: the occurrence is the event

    rid = parse_recurrence_id(recurrence_id, master.decoded("DTSTART"))

    if recurrence_range == THIS_AND_FUTURE:
        if _same_instant(rid, master.decoded("DTSTART")):
            return update_event(ics, uid, data)  # the first occurrence: same as editing the series
        new_series = Event()
        for key, value in master.items():
            if key not in ("UID", "SEQUENCE", "EXDATE", "RDATE"):
                new_series.add(key, value)
        new_series.add("UID", str(uuid.uuid4()).upper())
        _apply_fields(new_series, data, keep_rrule=not data.get("rrule"))
        if not data.get("rrule") and "RRULE" in master:
            rule = vRecur(dict(master["RRULE"]))
            remaining = _remaining_count(master, rid)
            if remaining is not None:
                rule["COUNT"] = [remaining]
            new_series["RRULE"] = rule
        _end_series_before(master, rid)
        _drop_overrides_from(cal, overrides, rid)
        _bump_sequence(master)
        _fill_timezones(cal)
        other = _new_calendar_like(cal)
        new_series["SEQUENCE"] = 0
        other.add_component(new_series)
        _fill_timezones(other)
        return cal.to_ical().decode(), other.to_ical().decode()

    # A single occurrence: write (or replace) its override component.
    for o in overrides:
        if _same_instant(o.decoded("RECURRENCE-ID"), rid):
            cal.subcomponents.remove(o)
    override = Event()
    for key, value in master.items():
        if key not in ("RRULE", "RDATE", "EXDATE", "SEQUENCE"):
            override.add(key, value)
    override.add("RECURRENCE-ID", rid)
    _apply_fields(override, data, keep_rrule=True)
    override.pop("RRULE", None)
    override["SEQUENCE"] = int(master.get("SEQUENCE", 0))
    _bump_sequence(override)
    cal.add_component(override)
    _fill_timezones(cal)
    return cal.to_ical().decode(), None


def delete_event(
    ics: str,
    uid: str,
    recurrence_id: str | None = None,
    recurrence_range: str | None = None,
) -> str | None:
    """Apply a delete. Returns the object's new data, or None to delete the whole object."""
    if not recurrence_id:
        return None
    cal = Calendar.from_ical(ics)
    master, overrides = _split(cal, uid)
    first = master.decoded("DTSTART")
    rid = parse_recurrence_id(recurrence_id, first)

    if recurrence_range == THIS_AND_FUTURE:
        if _same_instant(rid, first):
            return None
        _end_series_before(master, rid)
        _drop_overrides_from(cal, overrides, rid)
        _bump_sequence(master)
        return cal.to_ical().decode()

    for o in list(overrides):
        if _same_instant(o.decoded("RECURRENCE-ID"), rid):
            cal.subcomponents.remove(o)
    if "RRULE" not in master and "RDATE" not in master:
        return None  # a one-off event: deleting its only occurrence deletes it
    master.add("EXDATE", rid)
    _bump_sequence(master)
    return cal.to_ical().decode()
