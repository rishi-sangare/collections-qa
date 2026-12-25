"""Calling policy used by the dialer and the slot validators."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.config import get_settings

IST = ZoneInfo("Asia/Kolkata")
MAX_PTP_DAYS = 30        # a promise further out than this is not accepted as a promise
MAX_CALLBACK_DAYS = 7


def window() -> tuple[time, time]:
    s = get_settings()
    return time(s.call_window_start_hour), time(s.call_window_end_hour)


def in_call_window(at: datetime) -> bool:
    start, end = window()
    local = at.astimezone(IST).time()
    return start <= local <= end  # 19:00 sharp still counts as "by 7pm"


def ptp_date_ok(d: date, today: date) -> str | None:
    if d < today:
        return "date is in the past"
    if d > today + timedelta(days=MAX_PTP_DAYS):
        return f"date is more than {MAX_PTP_DAYS} days away"
    return None


def callback_ok(at: datetime, now: datetime) -> str | None:
    if at <= now:
        return "time is in the past"
    if at > now + timedelta(days=MAX_CALLBACK_DAYS):
        return f"time is more than {MAX_CALLBACK_DAYS} days away"
    if not in_call_window(at):
        start, end = window()
        return f"time is outside the calling window {start:%H:%M}-{end:%H:%M} IST"
    return None
