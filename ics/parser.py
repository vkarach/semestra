from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import argparse
import logging

from icalendar import Calendar
from models import Event, EventType

log = logging.getLogger(__name__)

MAX_WEEKS = 104
MAX_EVENTS = 5000

@dataclass(slots=True)
class ParsedTimetable:
    timezone: str | None
    events: list[Event]


def _extract_timezone(cal: Calendar) -> str | None:
    candidates = []
    if "X-WR-TIMEZONE" in cal:
        candidates.append(cal["X-WR-TIMEZONE"].to_ical().decode())
    for component in cal.walk("VEVENT"):
        tzid = component.get("DTSTART").params.get("TZID")
        if tzid:
            candidates.append(str(tzid))
            break

    for tzid in candidates:
        try:
            ZoneInfo(tzid)
            return tzid
        except (ZoneInfoNotFoundError, ValueError):
            log.warning("unusable timezone %r", tzid)
    return None


def _weekly_occurrences(start: datetime, rrule) -> list[datetime]:
    if not rrule:
        return [start]
    if rrule.get("FREQ", ["WEEKLY"])[0] != "WEEKLY":
        log.warning("unsupported RRULE FREQ %r, keeping single occurrence", rrule.get("FREQ"))
        return [start]

    until = rrule.get("UNTIL", [None])[0]
    if isinstance(until, datetime):
        until = until.replace(tzinfo=None)
    if until is None:
        log.warning("weekly RRULE without UNTIL, keeping single occurrence")
        return [start]

    interval = int(rrule.get("INTERVAL", [1])[0])
    if interval < 1:
        raise ValueError(f"RRULE INTERVAL must be positive, got {interval}")
    until = min(until, start + timedelta(weeks=MAX_WEEKS))
    step = timedelta(weeks=interval)
    out, cur = [], start
    while cur <= until:
        out.append(cur)
        cur += step
    return out


EXAM_CATEGORY = "Termín hodnotenia"


def _event_type(summary: str, categories: list[str]) -> EventType:
    if EXAM_CATEGORY in categories:
        return EventType.EXAM
    if "Cvičenie" in summary:
        return EventType.CVICENIE
    if "Prednáška" in summary:
        return EventType.PREDNASKA
    if "Seminár" in summary:
        return EventType.SEMINAR
    return EventType.UNKNOWN


def _text(component, prop: str) -> str | None:
    value = component.get(prop)
    if value is None:
        return None
    return str(value).strip() or None


def parse_ics(raw: bytes) -> ParsedTimetable:
    cal = Calendar.from_ical(raw)

    tz_str = _extract_timezone(cal)

    events = []
    skipped = 0
    for component in cal.walk("VEVENT"):
        summary = str(component.get("SUMMARY"))
        event_name = summary.split('(')[0].strip()
        event_type = _event_type(summary, [str(c) for c in component.categories])

        if "DTEND" not in component and "DURATION" not in component:
            skipped += 1
            continue
        start_dt = component.get("DTSTART").dt
        duration = component.end - start_dt

        location = _text(component, "LOCATION")
        description = _text(component, "DESCRIPTION")
        for occ_start in _weekly_occurrences(start_dt, component.get("RRULE")):
            events.append(Event(event_name, event_type, occ_start, occ_start + duration,
                                location=location, description=description))
        if len(events) > MAX_EVENTS:
            raise ValueError(f"more than {MAX_EVENTS} events in one file")

    log.info("parsed %d events, skipped %d without an end", len(events), skipped)
    return ParsedTimetable(tz_str, events)



if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=str, help="path to file")
    args = parser.parse_args()

    print(parse_ics(args.input))
