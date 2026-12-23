"""Per-sub-broker bid/ask: a sub-broker's own spread on the live price.

market-data publishes ONE quote, widened by the platform's spread and
symmetric around the true mid. A sub-broker who has set their own spread rows
(spread_configs.owner_admin_id = them) gets their clients' quote rebuilt
around that same mid with the sub-broker's spread. Every place a tenant
client sees or trades a price uses `client_quote`, so the price shown in the
terminal is the price they fill at:

  * gateway /ws/prices, /instruments/prices/all, /instruments/{symbol}/price
  * algo / desktop price stream and its trade fills
  * web order fills (open, close) in trading_service
  * SL/TP triggers, pending-order triggers, stop-out equity

A sub-broker with no spread rows of their own (and every platform client)
gets the broadcast quote unchanged, at the cost of one cached lookup.

Lookups are cached, but a spread save or a client reassignment bumps a Redis
version key; each process checks it at most once a second and drops its
cache, so a change applies within about a second everywhere.
"""
from __future__ import annotations

import time
from decimal import Decimal
from typing import Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

CACHE_TTL_SEC = 30.0
VERSION_CHECK_SEC = 1.0

_seen_version: Optional[str] = None
_next_version_check = 0.0

# owner -> (expires_at, has_own_spread_rows)
_has_spreads: dict[UUID, tuple[float, bool]] = {}
# (owner, SYMBOL) -> (expires_at, (spread_value, spread_type, pip_size, digits) | None)
_spread: dict[tuple[UUID, str], tuple[float, Optional[tuple]]] = {}
# user_id -> (expires_at, owner)
_owner_of: dict[UUID, tuple[float, Optional[UUID]]] = {}


def clear_cache() -> None:
    _has_spreads.clear()
    _spread.clear()
    _owner_of.clear()


async def _sync_version() -> None:
    """Drop the cache when an admin changed spreads or assignments."""
    global _seen_version, _next_version_check
    now = time.monotonic()
    if now < _next_version_check:
        return
    _next_version_check = now + VERSION_CHECK_SEC
    try:
        from .redis_client import redis_client, TENANT_QUOTES_VERSION_KEY
        v = await redis_client.get(TENANT_QUOTES_VERSION_KEY)
    except Exception:
        return
    if v != _seen_version:
        if _seen_version is not None or v is not None:
            clear_cache()
        _seen_version = v


async def owner_of_user(db: AsyncSession, user_id: Optional[UUID]) -> Optional[UUID]:
    if user_id is None:
        return None
    await _sync_version()
    now = time.monotonic()
    hit = _owner_of.get(user_id)
    if hit and hit[0] > now:
        return hit[1]
    from .tenant_scope import client_owner_id
    owner = await client_owner_id(db, user_id)
    _owner_of[user_id] = (now + CACHE_TTL_SEC, owner)
    return owner


async def owner_has_spreads(db: AsyncSession, owner: Optional[UUID]) -> bool:
    if owner is None:
        return False
    await _sync_version()
    now = time.monotonic()
    hit = _has_spreads.get(owner)
    if hit and hit[0] > now:
        return hit[1]
    from .models import SpreadConfig
    has = (await db.execute(
        select(SpreadConfig.id).where(
            SpreadConfig.owner_admin_id == owner,
            SpreadConfig.is_enabled == True,  # noqa: E712
        ).limit(1)
    )).scalar_one_or_none() is not None
    _has_spreads[owner] = (now + CACHE_TTL_SEC, has)
    return has


async def _spread_for(db: AsyncSession, owner: UUID, symbol: str) -> Optional[tuple]:
    key = (owner, symbol.upper())
    now = time.monotonic()
    hit = _spread.get(key)
    if hit and hit[0] > now:
        return hit[1]
    from .models import Instrument
    from .instrument_pricing import resolve_spread_config
    inst = (await db.execute(
        select(Instrument).where(Instrument.symbol == symbol.upper())
    )).scalar_one_or_none()
    val = None
    if inst is not None:
        sv, st, _impact = await resolve_spread_config(db, inst, owner_id=owner)
        val = (sv, st, Decimal(str(inst.pip_size or "0.0001")), int(inst.digits or 5))
    _spread[key] = (now + CACHE_TTL_SEC, val)
    return val


async def owner_quote(
    db: AsyncSession, owner: Optional[UUID], symbol: str, bid, ask,
) -> tuple[Decimal, Decimal]:
    """Bid/ask for clients of `owner`, from the broadcast bid/ask."""
    b, a = Decimal(str(bid)), Decimal(str(ask))
    if owner is None or not await owner_has_spreads(db, owner):
        return b, a
    spec = await _spread_for(db, owner, symbol)
    if spec is None:
        return b, a
    from .instrument_pricing import symmetric_quote_from_mid
    sv, st, pip, digits = spec
    return symmetric_quote_from_mid((b + a) / Decimal("2"), sv, st, pip, digits)


async def client_quote(
    db: AsyncSession, user_id: Optional[UUID], symbol: str, bid, ask,
) -> tuple[Decimal, Decimal]:
    """Bid/ask a client sees and trades at."""
    return await owner_quote(db, await owner_of_user(db, user_id), symbol, bid, ask)


async def tenant_quoting_active(db: AsyncSession, user_id: Optional[UUID]) -> bool:
    """True when this client's quotes differ from the broadcast (their
    sub-broker has spread rows of their own)."""
    return await owner_has_spreads(db, await owner_of_user(db, user_id))


async def rewrite_tick(db: AsyncSession, owner: Optional[UUID], tick: dict) -> dict:
    """A published tick dict re-quoted for clients of `owner` (unchanged when
    the owner has no spread of their own)."""
    if owner is None or not await owner_has_spreads(db, owner):
        return tick
    sym = tick.get("symbol")
    if not sym or tick.get("bid") is None or tick.get("ask") is None:
        return tick
    b, a = await owner_quote(db, owner, sym, tick["bid"], tick["ask"])
    out = dict(tick)
    out["bid"], out["ask"] = float(b), float(a)
    out["spread"] = round(float(a - b), 8)
    return out
