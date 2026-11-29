# Editable CalDAV

Home Assistant's built-in CalDAV integration can **add** events but not **edit** or **delete** them. This integration adds calendar entities for the same CalDAV account that support all three. That covers the calendar panel, dashboard cards, and the `calendar.*` actions. It was built for iCloud but works with any CalDAV server.

## How it works

- **No second sign-in.** During setup you pick one of your existing **CalDAV** integration entries. The URL, username and password are read from that entry each time this one loads; nothing is copied. Change the password in the CalDAV integration and this follows.
- **Same events as core.** Reading and the "next event" state reuse Home Assistant's own CalDAV code, so events show up exactly as they do there.
- **Edits keep everything else.** Changes are applied to the stored iCalendar object, so alarms, attendees, Apple travel time and other properties written by other apps are kept. `SEQUENCE` and `LAST-MODIFIED` are bumped.

### Repeating events

| Action | Result on the server |
|---|---|
| Edit / delete **this event** | Override for that occurrence / `EXDATE` |
| Edit **this and following** | Series is split: the old one ends (`UNTIL`), a new series starts with the change (and keeps any remaining `COUNT`) |
| Delete **this and following** | Series ends (`UNTIL`) |
| Edit the first occurrence "and following" | Whole series is edited |

Home Assistant doesn't tell the editor whether an event repeats. So if an edit to a series arrives without a repeat rule, the existing rule is **kept**. A series never stops repeating by accident. To end one, delete "this and following".

## Install

1. Add this repository to the Marketplace (HACS) as an **Integration** and download it, then restart Home Assistant.
2. **Settings → Devices & services → Add integration → Editable CalDAV**, and pick your CalDAV account.

Entities are created as `calendar.editable_<name>`. You may want to disable the read-only duplicates from the core CalDAV integration.

## Requirements

- Home Assistant 2026.11 or newer with the core **CalDAV** integration set up.
