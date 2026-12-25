from datetime import date, datetime

import pytest
from pydantic import ValidationError

from app.models import Callback, PromiseToPay
from app.policy import IST

NOW = datetime(2026, 12, 28, 10, 30, tzinfo=IST)
CTX = {"now": NOW, "overdue_amount": 4500}


def test_ptp_ok():
    p = PromiseToPay.model_validate({"amount": 4500, "date": "2026-12-31"}, context=CTX)
    assert p.date == date(2026, 12, 31)


@pytest.mark.parametrize("slots", [
    {"amount": 4500, "date": "2026-12-27"},   # past
    {"amount": 4500, "date": "2027-02-28"},   # beyond 30 days
    {"amount": 9000, "date": "2026-12-31"},   # above overdue
    {"amount": 0, "date": "2026-12-31"},
])
def test_ptp_rejected(slots):
    with pytest.raises(ValidationError):
        PromiseToPay.model_validate(slots, context=CTX)


def test_callback_window():
    assert Callback.model_validate({"at": "2026-12-28T18:30:00+05:30"}, context=CTX)
    assert Callback.model_validate({"at": "2026-12-28T19:00:00+05:30"}, context=CTX)
    for bad in ("2026-12-28T19:30:00+05:30", "2026-12-29T07:30:00+05:30", "2026-12-28T09:00:00+05:30"):
        with pytest.raises(ValidationError):
            Callback.model_validate({"at": bad}, context=CTX)


def test_callback_naive_time_is_ist():
    cb = Callback.model_validate({"at": "2026-12-29T10:00:00"}, context=CTX)
    assert cb.at.utcoffset().total_seconds() == 5.5 * 3600
