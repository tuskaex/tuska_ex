"""MT4-style daily statistics per symbol: the day's OPEN, HIGH and LOW of the
BID, on the trading day MT4/MT5 servers use.

That day is NOT the UTC calendar day. FX servers run on "New York close" time:
server time = New York + 7 h, so 00:00 server time is 17:00 in New York —
22:00 UTC in winter (server UTC+2) and 21:00 UTC during US daylight saving
(server UTC+3). The Market Watch High / Low columns in MT4 are the bid range
since that moment; the platform used UTC midnight and mid prices, so its
High / Low never matched the LP's MT4.

The stats ride on every published tick (day_open / day_high / day_low), so
every terminal shows the same values without each client tracking its own.
They are persisted to one Redis hash so a market-data restart does not reset
the day, and on every start they are completed from the stored ticks of the
day (the `ticks` table), so a first start or a restart knows the whole day.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Optional

from packages.common.src.redis_client import redis_client

logger = logging.getLogger("market-data.day-stats")

DAY_STATS_KEY = "daystats"   # HASH: symbol -> JSON [server_day, open, high, low]


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    first_sunday = first + timedelta(days=(6 - first.weekday()) % 7)
    return first_sunday + timedelta(weeks=n - 1)


def server_utc_offset_hours(utc_dt: datetime) -> int:
    """+3 while the US is on daylight saving time, else +2.

    US rule (since 2007): DST from the second Sunday of March 02:00 EST
    (07:00 UTC) to the first Sunday of November 02:00 EDT (06:00 UTC).
    Written out rather than read from a tz database so it cannot depend on
    the container shipping tzdata.
    """
    y = utc_dt.year
    start = datetime.combine(_nth_sunday(y, 3, 2), dtime(7, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(y, 11, 1), dtime(6, 0), tzinfo=timezone.utc)
    return 3 if start <= utc_dt < end else 2


def server_day(epoch_s: float) -> str:
    """The server-time calendar date (YYYY-MM-DD) for a UTC epoch."""
    utc = datetime.fromtimestamp(epoch_s, tz=timezone.utc)
    return (utc + timedelta(hours=server_utc_offset_hours(utc))).date().isoformat()


def server_day_start_epoch(epoch_s: float) -> int:
    """UTC epoch of 00:00 server time on the server day containing epoch_s."""
    utc = datetime.fromtimestamp(epoch_s, tz=timezone.utc)
    off = server_utc_offset_hours(utc)
    local_midnight = datetime.combine((utc + timedelta(hours=off)).date(), dtime(0, 0),
                                      tzinfo=timezone.utc)
    return int((local_midnight - timedelta(hours=off)).timestamp())


class DayStats:
    def __init__(self) -> None:
        # symbol -> [server_day, open, high, low]
        self._stats: dict[str, list] = {}
        self._dirty: set[str] = set()

    def update(self, symbol: str, bid: float, epoch_s: float) -> tuple[float, float, float]:
        """Fold one bid into the symbol's day and return (open, high, low)."""
        day = server_day(epoch_s)
        s = self._stats.get(symbol)
        if s is None or day > s[0]:
            # First quote of a new server day: it opens the day.
            s = [day, bid, bid, bid]
            self._stats[symbol] = s
        elif day == s[0]:
            if bid > s[2]:
                s[2] = bid
            if bid < s[3]:
                s[3] = bid
        # else: a quote stamped before the rollover arriving after it —
        # never reopen yesterday.
        self._dirty.add(symbol)
        return s[1], s[2], s[3]

    def get(self, symbol: str) -> Optional[tuple[float, float, float]]:
        """The last known day's (open, high, low), whatever day it was.

        A market with no quote yet today keeps showing its last trading day
        (Friday's range over the weekend), the way MT4 does, until its first
        quote of the new day reopens it.
        """
        s = self._stats.get(symbol)
        return (s[1], s[2], s[3]) if s else None

    async def load(self) -> int:
        try:
            raw = await redis_client.hgetall(DAY_STATS_KEY)
        except Exception as exc:
            logger.warning("Day stats load failed: %s", exc)
            return 0
        n = 0
        for k, v in (raw or {}).items():
            try:
                sym = k.decode() if isinstance(k, bytes) else str(k)
                day, o, h, lo = json.loads(v)
                self._stats[sym] = [str(day), float(o), float(h), float(lo)]
                n += 1
            except Exception:
                continue
        return n

    async def merge_from_ticks(self, session_factory, now_s: float) -> int:
        """Fold every bid stored in the `ticks` table since today's server day
        began into today's stats: the open becomes the day's first stored
        bid, and the range widens to the stored low / high.

        This is what makes a first start or a restart know the WHOLE day
        rather than only what it has seen since. The ticks are the bids that
        were published, so the values are exact. Safe to run while ticks are
        flowing: a range only widens, and the stored first bid IS the open.
        """
        from sqlalchemy import text
        today = server_day(now_s)
        start = datetime.fromtimestamp(server_day_start_epoch(now_s), tz=timezone.utc)
        async with session_factory() as session:
            rows = (await session.execute(
                text(
                    "SELECT symbol, first(bid, time), min(bid), max(bid) "
                    "FROM ticks WHERE time >= :start GROUP BY symbol"
                ),
                {"start": start},
            )).all()
        n = 0
        for sym, o, lo, h in rows:
            try:
                o, lo, h = float(o), float(lo), float(h)
            except (TypeError, ValueError):
                continue
            s = self._stats.get(sym)
            if s is None or s[0] < today:
                self._stats[sym] = [today, o, h, lo]
            elif s[0] == today:
                s[1] = o
                s[2] = max(s[2], h)
                s[3] = min(s[3], lo)
            else:
                continue   # the day rolled over while the query ran
            self._dirty.add(sym)
            n += 1
        return n

    async def flush(self) -> None:
        if not self._dirty:
            return
        syms, self._dirty = self._dirty, set()
        mapping = {s: json.dumps(self._stats[s]) for s in syms if s in self._stats}
        if not mapping:
            return
        try:
            await redis_client.hset(DAY_STATS_KEY, mapping=mapping)
        except Exception as exc:
            self._dirty |= syms
            logger.debug("Day stats flush failed: %s", exc)
