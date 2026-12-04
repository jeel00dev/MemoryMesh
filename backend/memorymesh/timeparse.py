"""Turn a date or time phrase copied from a message into a UTC datetime.

Language models are unreliable at calendar arithmetic, so the extractor only
copies the phrase ("5 March", "10 March 12:00", "yesterday") and this module
resolves it against the message's reference time. All times are UTC.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9,
    "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}

_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}(?:,?\s+(\d{{4}}))?\b")
_MONTH_DAY = re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(\d{{4}}))?\b")
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})(?:[t\s](\d{2}):(\d{2})(?::(\d{2}))?)?")
_TIME = re.compile(r"\b(\d{1,2}):(\d{2})(?::\d{2})?\s*(am|pm)?\b|\b(\d{1,2})\s*(am|pm)\b")
_WEEKDAY = re.compile(r"\b(last|next|this|on)?\s*(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b")


def _time_of_day(text: str) -> tuple[int, int] | None:
    m = _TIME.search(text)
    if not m:
        return None
    if m.group(4):  # "3 pm"
        hour, minute, meridiem = int(m.group(4)), 0, m.group(5)
    else:
        hour, minute, meridiem = int(m.group(1)), int(m.group(2)), m.group(3)
    if meridiem == "pm" and hour < 12:
        hour += 12
    if meridiem == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    return hour, minute


def resolve(phrase: str, reference: datetime, *, future: bool = False) -> datetime | None:
    """Resolve `phrase` relative to `reference`. `future` prefers upcoming dates (plans)."""
    text = phrase.strip().lower()
    if not text:
        return None
    reference = reference.astimezone(timezone.utc)
    clock = _time_of_day(_ISO.sub(" ", text))

    def at(day: datetime) -> datetime:
        hour, minute = clock if clock else (0, 0)
        return day.replace(hour=hour, minute=minute, second=0, microsecond=0)

    m = _ISO.search(text)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hour = int(m.group(4)) if m.group(4) else (clock[0] if clock else 0)
        minute = int(m.group(5)) if m.group(5) else (clock[1] if clock else 0)
        return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)

    for pattern, day_group, month_group, year_group in ((_DAY_MONTH, 1, 2, 3), (_MONTH_DAY, 2, 1, 3)):
        m = pattern.search(text)
        if m:
            month = MONTHS[m.group(month_group).rstrip(".")]
            day = int(m.group(day_group))
            year = int(m.group(year_group)) if m.group(year_group) else reference.year
            try:
                result = at(datetime(year, month, day, tzinfo=timezone.utc))
            except ValueError:
                return None
            if not m.group(year_group):  # no year given: pick the occurrence nearest the reference
                if not future and result > reference + timedelta(days=31):
                    result = result.replace(year=year - 1)
                elif future and result < reference - timedelta(days=31):
                    result = result.replace(year=year + 1)
            return result

    midnight = reference.replace(hour=0, minute=0, second=0, microsecond=0)
    if "yesterday" in text:
        return at(midnight - timedelta(days=1))
    if "tomorrow" in text:
        return at(midnight + timedelta(days=1))
    if "today" in text or "tonight" in text or "this morning" in text:
        return at(midnight)
    if text in ("now", "just now", "right now"):
        return reference

    m = _WEEKDAY.search(text)
    if m:
        target = WEEKDAYS[m.group(2)]
        delta = (reference.weekday() - target) % 7
        if m.group(1) == "next" or (future and m.group(1) != "last"):
            ahead = (target - reference.weekday()) % 7 or 7
            return at(midnight + timedelta(days=ahead))
        if m.group(1) == "last" and delta == 0:
            delta = 7
        return at(midnight - timedelta(days=delta))

    if clock:  # a time of day alone refers to the reference day
        return at(midnight)
    return None
