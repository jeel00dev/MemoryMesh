from datetime import datetime, timezone

import pytest

from memorymesh.timeparse import resolve

REF = datetime(2026, 3, 10, 12, 1, tzinfo=timezone.utc)  # a Tuesday


def d(day, hour=0, minute=0, month=3, year=2026):
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


@pytest.mark.parametrize("phrase, expected", [
    ("5 March", d(5)),
    ("on 6 March, not 5 March", d(6)),
    ("effective 1 March", d(1)),
    ("March 6th", d(6)),
    ("10 March 12:00", d(10, 12)),
    ("12:00", d(10, 12)),
    ("3 pm", d(10, 15)),
    ("2026-03-05", d(5)),
    ("2026-03-05T12:30Z", d(5, 12, 30)),
    ("yesterday", d(9)),
    ("last Monday", d(9)),
    ("on Friday", d(6)),
    ("1 Dec", d(1, month=12, year=2025)),  # no year: the nearest past occurrence
    ("", None),
    ("soon", None),
])
def test_resolves_phrases_against_the_reference(phrase, expected):
    assert resolve(phrase, REF) == expected


def test_plans_prefer_upcoming_dates():
    assert resolve("Friday", REF, future=True) == d(13)
    assert resolve("2 January", datetime(2026, 12, 20, tzinfo=timezone.utc), future=True) == d(2, month=1, year=2027)
