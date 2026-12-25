from datetime import date

import pytest

from app.spoken_dates import parse_spoken_date


@pytest.mark.parametrize("text,expected", [
    ("Twelfth October, two thousand one", date(2001, 10, 12)),
    ("7/11/1989", date(1989, 11, 7)),
    ("Bees March unees sau pachaasi", date(1985, 3, 20)),
    ("छब्बीस जनवरी उन्नीस सौ नब्बे", date(1990, 1, 26)),
    ("२६ जनवरी १९९०", date(1990, 1, 26)),
    ("December 9th, 87", date(1987, 12, 9)),
    ("Main sochke batata hoon", None),
    ("31 February 1990", None),
])
def test_parse_spoken_date(text, expected):
    assert parse_spoken_date(text) == expected


from datetime import datetime
from zoneinfo import ZoneInfo

from app.spoken_dates import parse_spoken_time

NOW = datetime(2026, 12, 28, 10, 30, tzinfo=ZoneInfo("Asia/Kolkata"))


@pytest.mark.parametrize("text,expected", [
    ("Achha, kal subah 11 baje call karna", (29, 11, 0)),
    ("Shaam saade saat baje", (28, 19, 30)),
    ("theek hai, saade chhe baje", (28, 18, 30)),
    ("रात 9 बजे कॉल करना", (28, 21, 0)),
    ("Tomorrow at 10 am", (29, 10, 0)),
    ("parso dopahar 2 baje", (30, 14, 0)),
    ("Call me at 4:15 pm on Friday", (1, 16, 15)),
    ("Main 2 jan ko bhar dunga", None),
    ("Don't call here", None),
])
def test_parse_spoken_time(text, expected):
    got = parse_spoken_time(text, NOW)
    assert (got and (got.day, got.hour, got.minute)) == expected or (got is None and expected is None)
