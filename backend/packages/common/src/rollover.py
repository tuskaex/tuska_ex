"""Daily rollover moments, the MT4 way.

FX servers run on "New York close" time: server time = New York + 7 h, so a
trading day ends at 00:00 server time = 17:00 New York (21:00 UTC while the US
is on daylight time, 22:00 UTC otherwise). Swap is booked at that moment for
every position still open, once for each trading day Monday to Friday; the
nights of Saturday and Sunday have no rollover. The weekend is covered by the
triple swap on one weekday (Wednesday by default), as in MT4.

The US daylight rule is written out so nothing here depends on the container
shipping tzdata.
"""
from datetime import date, datetime, time, timedelta, timezone

UTC = timezone.utc


def _nth_sunday(year: int, month: int, n: int) -> date:
    """n-th Sunday (n >= 1) of a month."""
    d = date(year, month, 1)
    d += timedelta(days=(6 - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _us_dst(utc_dt: datetime) -> bool:
    """US daylight time: 2nd Sunday of March 07:00 UTC -> 1st Sunday of November 06:00 UTC."""
    if utc_dt.tzinfo is None:
        utc_dt = utc_dt.replace(tzinfo=UTC)
    y = utc_dt.year
    start = datetime.combine(_nth_sunday(y, 3, 2), time(7, 0), UTC)
    end = datetime.combine(_nth_sunday(y, 11, 1), time(6, 0), UTC)
    return start <= utc_dt < end

#: MT4's default "3-days swap" weekday (0 = Monday ... 6 = Sunday).
DEFAULT_TRIPLE_SWAP_DAY = 2


def server_utc_offset_hours(utc_dt: datetime) -> int:
    """+3 while the US is on daylight saving time, else +2."""
    return 3 if _us_dst(utc_dt) else 2


def rollover_utc(trading_day: date) -> datetime:
    """UTC moment at which `trading_day` (a server-time date) ends: 00:00
    server time on the following day."""
    nxt = datetime.combine(trading_day + timedelta(days=1), time(0, 0), UTC)
    # The offset is read a few hours before the moment; US clocks change on a
    # Sunday morning, never near a Monday-Friday rollover, so this is exact.
    return nxt - timedelta(hours=server_utc_offset_hours(nxt - timedelta(hours=3)))


def server_date(utc_dt: datetime) -> date:
    """The server-time calendar date of a UTC moment."""
    if utc_dt.tzinfo is None:
        utc_dt = utc_dt.replace(tzinfo=UTC)
    return (utc_dt + timedelta(hours=server_utc_offset_hours(utc_dt))).date()


def rollovers_between(start_utc: datetime, end_utc: datetime) -> list[tuple[datetime, date]]:
    """Every rollover R with start_utc < R <= end_utc, oldest first, as
    (R in UTC, the server-time trading day that R ends). Only trading days
    Monday to Friday have a rollover."""
    if start_utc.tzinfo is None:
        start_utc = start_utc.replace(tzinfo=UTC)
    if end_utc.tzinfo is None:
        end_utc = end_utc.replace(tzinfo=UTC)
    out: list[tuple[datetime, date]] = []
    if end_utc <= start_utc:
        return out
    day = server_date(start_utc) - timedelta(days=1)
    last = server_date(end_utc)
    while day <= last:
        if day.weekday() <= 4:
            r = rollover_utc(day)
            if start_utc < r <= end_utc:
                out.append((r, day))
        day += timedelta(days=1)
    return out


def last_rollover_at_or_before(now_utc: datetime) -> datetime:
    """The most recent rollover at or before `now_utc`."""
    found = rollovers_between(now_utc - timedelta(days=7), now_utc)
    return found[-1][0]


def swap_multiplier(trading_day: date, triple_swap_day) -> int:
    """3 on the configured triple-swap weekday, else 1."""
    td = DEFAULT_TRIPLE_SWAP_DAY if triple_swap_day is None else int(triple_swap_day)
    return 3 if trading_day.weekday() == td else 1
