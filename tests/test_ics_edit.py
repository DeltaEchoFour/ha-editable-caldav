import sys, pathlib
import importlib.util
_spec = importlib.util.spec_from_file_location("ics_edit", pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "editable_caldav" / "ics_edit.py")
_mod = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_mod); sys.modules["ics_edit"] = _mod
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from icalendar import Calendar
import ics_edit as E

NY = ZoneInfo("America/New_York")
ONE = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Apple Inc.//iCloud//EN
BEGIN:VEVENT
UID:ABC-1
DTSTAMP:20261101T000000Z
DTSTART;TZID=America/New_York:20261130T090000
DTEND;TZID=America/New_York:20261130T100000
SUMMARY:Gift bag - Lauren
LOCATION:Home
X-APPLE-TRAVEL-ADVISORY-BEHAVIOR:AUTOMATIC
END:VEVENT
END:VCALENDAR
"""
WEEKLY = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Apple Inc.//iCloud//EN
BEGIN:VEVENT
UID:W-1
DTSTAMP:20261101T000000Z
DTSTART;TZID=America/New_York:20261102T180000
DTEND;TZID=America/New_York:20261102T190000
RRULE:FREQ=WEEKLY;COUNT=10
SUMMARY:Soccer
SEQUENCE:2
END:VEVENT
BEGIN:VEVENT
UID:W-1
RECURRENCE-ID;TZID=America/New_York:20261123T180000
DTSTART;TZID=America/New_York:20261123T183000
DTEND;TZID=America/New_York:20261123T193000
SUMMARY:Soccer (late)
END:VEVENT
END:VCALENDAR
"""
ALLDAY = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:D-1
DTSTART;VALUE=DATE:20261201
DTEND;VALUE=DATE:20261202
RRULE:FREQ=DAILY
SUMMARY:Advent
END:VEVENT
END:VCALENDAR
"""
def evs(ics): return [e for e in Calendar.from_ical(ics).walk("VEVENT")]
def data(s, a, b, **k): return {"summary": s, "dtstart": a, "dtend": b, **k}

# 1. edit a one-off event; Apple's extra properties survive
new, extra = E.update_event(ONE, "ABC-1", data("Gift bags", datetime(2026,11,30,10,tzinfo=NY), datetime(2026,11,30,11,tzinfo=NY), description="for Lauren"))
[e] = evs(new); assert extra is None
assert str(e["SUMMARY"]) == "Gift bags" and e.decoded("DTSTART") == datetime(2026,11,30,10,tzinfo=NY)
assert "LOCATION" not in e and str(e["DESCRIPTION"]) == "for Lauren"
assert "X-APPLE-TRAVEL-ADVISORY-BEHAVIOR" in e and int(e["SEQUENCE"]) == 1
assert "BEGIN:VTIMEZONE" in new
# 2. delete one-off -> whole object
assert E.delete_event(ONE, "ABC-1") is None
assert E.delete_event(ONE, "ABC-1", "2026-11-30 09:00:00-05:00") is None
# 3. delete a single occurrence of a series -> EXDATE (HA's str() form)
out = E.delete_event(WEEKLY, "W-1", "2026-11-09 18:00:00-05:00")
m = [e for e in evs(out) if "RECURRENCE-ID" not in e][0]
ex = m.get("EXDATE"); ex = ex if isinstance(ex, list) else [ex]
assert ex[0].dts[0].dt == datetime(2026,11,9,18,tzinfo=NY), ex[0].dts[0].dt
# 3b. deleting the overridden occurrence removes the override as well
out = E.delete_event(WEEKLY, "W-1", "20261123T230000Z")
assert len(evs(out)) == 1
# 4. delete this and following -> UNTIL, COUNT gone, later override dropped
out = E.delete_event(WEEKLY, "W-1", "2026-11-16 18:00:00-05:00", "THISANDFUTURE")
[m] = evs(out); r = m["RRULE"]
assert "COUNT" not in r and r["UNTIL"][0] < datetime(2026,11,16,23,tzinfo=ZoneInfo("UTC")) and r["UNTIL"][0] > datetime(2026,11,9,23,tzinfo=ZoneInfo("UTC"))
# 4b. from the first occurrence -> delete whole object
assert E.delete_event(WEEKLY, "W-1", "2026-11-02 18:00:00-05:00", "THISANDFUTURE") is None
# 5. edit one occurrence -> override added, master untouched
out, extra = E.update_event(WEEKLY, "W-1", data("Soccer (field 2)", datetime(2026,11,9,18,tzinfo=NY), datetime(2026,11,9,19,tzinfo=NY)), "2026-11-09 18:00:00-05:00")
es = evs(out); assert len(es) == 3 and extra is None
o = [e for e in es if "RECURRENCE-ID" in e and e.decoded("RECURRENCE-ID") == datetime(2026,11,9,18,tzinfo=NY)][0]
assert str(o["SUMMARY"]) == "Soccer (field 2)" and "RRULE" not in o
m = [e for e in es if "RECURRENCE-ID" not in e][0]; assert str(m["SUMMARY"]) == "Soccer" and "COUNT" in m["RRULE"]
# 5b. re-editing an existing override replaces it
out, _ = E.update_event(WEEKLY, "W-1", data("Soccer (later)", datetime(2026,11,23,19,tzinfo=NY), datetime(2026,11,23,20,tzinfo=NY)), "2026-11-23 18:00:00-05:00")
assert len(evs(out)) == 2 and "Soccer (later)" in out and "Soccer (late)\r" not in out
# 6. edit whole series, keep repeating
out, _ = E.update_event(WEEKLY, "W-1", data("Futbol", datetime(2026,11,2,18,tzinfo=NY), datetime(2026,11,2,19,tzinfo=NY), rrule="FREQ=WEEKLY;COUNT=10"))
m = [e for e in evs(out) if "RECURRENCE-ID" not in e][0]; assert str(m["SUMMARY"]) == "Futbol" and int(m["SEQUENCE"]) == 3
# 6b. edit whole series with no rrule sent -> keeps repeating and keeps overrides
out, _ = E.update_event(WEEKLY, "W-1", data("Renamed", datetime(2026,11,2,18,tzinfo=NY), datetime(2026,11,2,19,tzinfo=NY)))
m = [e for e in evs(out) if "RECURRENCE-ID" not in e][0]
assert len(evs(out)) == 2 and m["RRULE"]["COUNT"] == [10] and str(m["SUMMARY"]) == "Renamed"
# 6c. a new rule replaces the old one
out, _ = E.update_event(WEEKLY, "W-1", data("Biweekly", datetime(2026,11,2,18,tzinfo=NY), datetime(2026,11,2,19,tzinfo=NY), rrule="FREQ=WEEKLY;INTERVAL=2"))
m = [e for e in evs(out) if "RECURRENCE-ID" not in e][0]; assert m["RRULE"]["INTERVAL"] == [2] and "COUNT" not in m["RRULE"]
# 7. edit this and following -> split into two series
out, extra = E.update_event(WEEKLY, "W-1", data("Soccer (new coach)", datetime(2026,11,16,17,tzinfo=NY), datetime(2026,11,16,18,tzinfo=NY)), "2026-11-16 18:00:00-05:00", "THISANDFUTURE")
[old] = evs(out); assert "UNTIL" in old["RRULE"] and str(old["SUMMARY"]) == "Soccer"
[nw] = evs(extra); assert str(nw["UID"]) != "W-1" and str(nw["SUMMARY"]) == "Soccer (new coach)" and nw["RRULE"]["FREQ"] == ["WEEKLY"] and nw["RRULE"]["COUNT"] == [8]
assert "BEGIN:VTIMEZONE" in extra
# 8. all-day series: delete one day, ISO date forms
out = E.delete_event(ALLDAY, "D-1", "2026-12-05")
m = evs(out)[0]; ex = m["EXDATE"]; ex = ex if isinstance(ex, list) else [ex]
assert ex[0].dts[0].dt == date(2026,12,5)
out = E.delete_event(ALLDAY, "D-1", "20261210", "THISANDFUTURE")
assert evs(out)[0]["RRULE"]["UNTIL"][0] == date(2026,12,9)
out, _ = E.update_event(ALLDAY, "D-1", data("Advent!", date(2026,12,3), date(2026,12,4)), "2026-12-03")
assert len(evs(out)) == 2
print("all ics_edit tests passed")
out, extra = E.update_event(ONE, "ABC-1", data("Moved", datetime(2026,11,30,12,tzinfo=NY), datetime(2026,11,30,13,tzinfo=NY)), "2026-11-30 09:00:00-05:00")
assert len(evs(out)) == 1 and "RECURRENCE-ID" not in evs(out)[0] and extra is None
print("one-off occurrence edit ok")
