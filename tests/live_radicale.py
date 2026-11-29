"""Exercise the same caldav calls calendar.py makes, against a live server."""
import sys, pathlib
import importlib.util
_spec = importlib.util.spec_from_file_location("ics_edit", pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "editable_caldav" / "ics_edit.py")
_mod = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_mod); sys.modules["ics_edit"] = _mod
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from caldav.davclient import DAVClient
from caldav.lib.error import NotFoundError
import ics_edit as E

NY = ZoneInfo("America/New_York")
c = DAVClient("http://127.0.0.1:5232/", username="don", password="x")
p = c.get_principal()
cal = p.make_calendar(name="Family")
hrefs = {}
search = cal.search
def rec(*a, **k):
    found = search(*a, **k)
    for o in found or []:
        hrefs[str(o.vobject_instance.vevent.uid.value)] = str(o.url)
    return found
cal.search = rec

def find(uid):
    h = hrefs.get(uid)
    if h:
        try: return cal.event_by_url(h)
        except NotFoundError: hrefs.pop(uid, None)
    return cal.get_event_by_uid(uid)

def write(obj, new, extra=None):
    if new is None: obj.delete()
    else:
        obj.data = new; obj.save(increase_seqno=False, only_this_recurrence=False)
    if extra: cal.add_event(ical=extra, increase_seqno=False)

def window(): 
    return cal.search(start=datetime(2026,11,1,tzinfo=NY), end=datetime(2027,2,1,tzinfo=NY), event=True, expand=True)
def summaries(): return sorted((str(o.vobject_instance.vevent.dtstart.value), o.vobject_instance.vevent.summary.value) for o in window())

# create like core does
cal.add_event(summary="Gift bag - Lauren", dtstart=datetime(2026,11,30,9,tzinfo=NY), dtend=datetime(2026,11,30,10,tzinfo=NY))
cal.add_event(summary="Soccer", dtstart=datetime(2026,11,2,18,tzinfo=NY), dtend=datetime(2026,11,2,19,tzinfo=NY), rrule={"FREQ":"WEEKLY","COUNT":6})
evs = window(); print(len(evs), "occurrences visible")
gift = [o for o in evs if o.vobject_instance.vevent.summary.value.startswith("Gift")][0].vobject_instance.vevent
soc = [o for o in evs if o.vobject_instance.vevent.summary.value == "Soccer"]
soc_uid = soc[0].vobject_instance.vevent.uid.value
rid3 = str(soc[2].vobject_instance.vevent.recurrence_id.value)   # how core reports it
print("core-style recurrence_id:", rid3)

# edit the one-off (the failing case from the dashboard)
o = find(gift.uid.value)
new, extra = E.update_event(o.data, gift.uid.value, {"summary":"Gift bag - Lauren","dtstart":datetime(2026,11,30,6,tzinfo=NY),"dtend":datetime(2026,11,30,7,tzinfo=NY)})
write(o, new, extra)
# edit one soccer occurrence, delete another, then split the rest
o = find(soc_uid); new, extra = E.update_event(o.data, soc_uid, {"summary":"Soccer (field 2)","dtstart":datetime(2026,11,16,18,30,tzinfo=NY),"dtend":datetime(2026,11,16,19,30,tzinfo=NY)}, rid3); write(o,new,extra)
rid2 = str(soc[1].vobject_instance.vevent.recurrence_id.value)
o = find(soc_uid); write(o, E.delete_event(o.data, soc_uid, rid2))
rid5 = str(soc[4].vobject_instance.vevent.recurrence_id.value)
o = find(soc_uid); new, extra = E.update_event(o.data, soc_uid, {"summary":"Soccer (new coach)","dtstart":datetime(2026,11,30,17,tzinfo=NY),"dtend":datetime(2026,11,30,18,tzinfo=NY)}, rid5, "THISANDFUTURE"); write(o,new,extra)
for s in summaries(): print("  ", s)
# delete the one-off entirely
o = find(gift.uid.value); write(o, E.delete_event(o.data, gift.uid.value))
assert not any("Gift" in s for _, s in summaries())
print("objects on server:", len(cal.events()))
