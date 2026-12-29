"""Swap engine — the MT4 way.

Swap is booked at the daily rollover, 00:00 server time (17:00 New York;
21:00 UTC in US summer, 22:00 UTC otherwise), on every position that is open
at that moment. There is one rollover per trading day Monday to Friday and
none for Saturday or Sunday; the triple-swap weekday (Wednesday unless the
rule says otherwise) books three nights to cover the weekend.

Amount per rollover = Long or Short (USD per lot, from Config > Swaps)
× lots × (3 on the triple-swap day, else 1). A negative value is a charge, a
positive value a credit. The rule is resolved per position through the full
priority chain (account → account type → symbol → segment → all symbols →
instrument setting); with no rule at any level nothing is booked.

Exempt: swap-free account types (Islamic), users marked Islamic, swap-free
rules, fully-funded ("Smart Trade") positions and 1:1 accounts.

This is the ONLY swap engine (the risk engine's old 21:00 job is gone).
Idempotency: positions.last_swap_at holds the last rollover booked; each
rollover is booked once even with several gateway workers (engine_lock).
"""
import asyncio
import logging
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from packages.common.src.database import AsyncSessionLocal
from packages.common.src.engine_lock import engine_lock
from packages.common.src.models import (
    AccountGroup, Position, PositionStatus, TradingAccount, Transaction, User,
)
from packages.common.src.instrument_pricing import resolve_swap
from packages.common.src.rollover import (
    last_rollover_at_or_before, rollovers_between, swap_multiplier,
)

logger = logging.getLogger("overnight-fee-engine")

TICK_INTERVAL = 60  # book within a minute of the rollover
#: Never book more than this many missed rollovers in one go (engine outage).
MAX_CATCH_UP = 10
_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class OvernightFeeEngine:
    def __init__(self):
        self._running = False

    async def start(self):
        self._running = True
        logger.info("Swap engine started (MT4 rollover 00:00 server time, tick=%ds)", TICK_INTERVAL)
        asyncio.create_task(self._run())

    async def stop(self):
        self._running = False

    async def _run(self):
        while self._running:
            try:
                # Leader-election: with `--workers N` only one gateway
                # process may book a rollover, otherwise every position
                # would be booked N times.
                async with engine_lock("overnight_fee", ttl_seconds=300) as is_leader:
                    if is_leader:
                        async with AsyncSessionLocal() as db:
                            n = await charge_due_positions(db)
                            # Commit even when nothing was booked: positions
                            # with no rule (or exempt) still move last_swap_at
                            # to the rollover just passed, so a rule added later
                            # never books nights from before it existed.
                            await db.commit()
                            if n:
                                logger.info("Swap: booked %d position-rollovers", n)
            except Exception as e:
                logger.error("Swap engine error: %s", e, exc_info=True)
            await asyncio.sleep(TICK_INTERVAL)


async def charge_due_positions(db: AsyncSession, now: Optional[datetime] = None) -> int:
    """Book every rollover not yet booked on every open position that was
    open at that rollover. Returns the number of swap bookings made."""
    now = _aware(now) or datetime.now(timezone.utc)
    latest = last_rollover_at_or_before(now)

    rows = (await db.execute(
        select(Position)
        .options(
            selectinload(Position.instrument),
            selectinload(Position.account).selectinload(TradingAccount.account_group),
        )
        .where(
            Position.status == PositionStatus.OPEN,
            Position.created_at < latest,
            or_(Position.last_swap_at.is_(None), Position.last_swap_at < latest),
        )
    )).scalars().all()

    booked = 0
    islamic_cache: dict = {}
    for pos in rows:
        opened = _aware(pos.created_at)
        since = max(x for x in (opened, _aware(pos.last_swap_at)) if x is not None)
        due = rollovers_between(since, now)[-MAX_CATCH_UP:]
        if not due:
            pos.last_swap_at = latest
            continue

        account = pos.account
        instrument = pos.instrument
        if account is None or instrument is None:
            continue

        ag: AccountGroup | None = account.account_group
        exempt = (ag is not None and bool(ag.swap_free)) \
            or bool(getattr(pos, "is_fully_funded", False)) \
            or int(account.leverage or 1) <= 1
        if not exempt and account.user_id is not None:
            if account.user_id not in islamic_cache:
                islamic_cache[account.user_id] = bool((await db.execute(
                    select(User.is_islamic).where(User.id == account.user_id)
                )).scalar_one_or_none())
            exempt = islamic_cache[account.user_id]
        if exempt:
            pos.last_swap_at = due[-1][0]
            continue

        side = str(getattr(pos.side, "value", pos.side) or "buy").lower()
        per_lot, is_free, triple_day = await resolve_swap(
            db, instrument, "long" if side in ("buy", "long") else "short",
            user_id=account.user_id, account_group_id=account.account_group_id,
        )
        lots = Decimal(str(pos.lots or 0))
        if is_free or per_lot == 0 or lots <= 0:
            pos.last_swap_at = due[-1][0]
            continue

        for rollover_at, trading_day in due:
            mult = swap_multiplier(trading_day, triple_day)
            amount = (per_lot * lots * mult).quantize(Decimal("0.01"))
            if amount != 0:
                old_balance = Decimal(str(account.balance or 0))
                old_equity = (Decimal(str(account.equity)) if account.equity is not None
                              else old_balance + Decimal(str(account.credit or 0)))
                account.balance = old_balance + amount
                account.equity = old_equity + amount
                account.free_margin = old_equity + amount - Decimal(str(account.margin_used or 0))
                pos.swap = Decimal(str(pos.swap or 0)) + amount
                db.add(Transaction(
                    user_id=account.user_id,
                    account_id=account.id,
                    type="swap",
                    amount=amount,
                    balance_after=account.balance,
                    reference_id=pos.id,
                    description=(
                        f"Swap {instrument.symbol} {side.upper()} {lots:.2f} lot × {per_lot:+.2f} USD"
                        f"{' × 3 (triple day)' if mult == 3 else ''} — rollover of "
                        f"{_DAYS[trading_day.weekday()]} {trading_day.isoformat()}"
                    ),
                ))
                booked += 1
            pos.last_swap_at = rollover_at

    return booked


overnight_fee_engine = OvernightFeeEngine()
