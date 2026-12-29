"""Per-account spread for order fills, price streams and engines.

Config > Spreads has rules per account (scope "user") and per account type
(scope "account_group") on top of the instrument / segment / all-symbols
rules. market-data publishes ONE quote for everybody (the platform's rules,
or the LP's own bid/ask when there is none) and tenant_quotes re-quotes it
for clients of a sub-broker who has spread rules of their own.

With USER_SPREAD_AT_EXECUTION on, an account whose own rule gives a different
spread gets its quote rebuilt around the same broadcast mid with that rule —
and that one quote is used everywhere the account is known: order fills
(open, close, desktop and API connector), pending-order and SL/TP triggers,
stop-out, the positions list, the web and desktop price streams and the REST
price endpoints. So the price shown is the price filled.

Every other account keeps tenant_quotes.client_quote exactly as before
(the broadcast quote for platform clients). With the flag off nothing here
changes any price.

Rules are read once into memory and refreshed every TTL seconds (or at once
when tenant_quotes' Redis version key moves), so applying them per tick is a
dict lookup. resolve_overrides() mirrors instrument_pricing.resolve_spread_config.
"""
import asyncio
import logging
import time
from decimal import Decimal
from typing import Dict, Optional, Tuple
from uuid import UUID

from sqlalchemy import select

from packages.common.src.config import get_settings
from packages.common.src.database import AsyncSessionLocal
from packages.common.src.instrument_pricing import symmetric_quote_from_mid
from packages.common.src.models import (
    AccountGroup, Instrument, InstrumentConfig, SpreadConfig, TradingAccount,
)

logger = logging.getLogger("user-spread")

TTL_SEC = 30.0
VERSION_CHECK_SEC = 1.0
# symbol -> (spread_value, spread_type, pip_size, digits, price_impact)
Overrides = Dict[str, Tuple[Decimal, str, Decimal, int, Decimal]]


class _Snapshot:
    def __init__(self, rules, instruments, impacts, markups):
        self.rules = rules              # list of dict rows (enabled SpreadConfig)
        self.instruments = instruments  # symbol -> (id, segment_id, pip, digits)
        self.impacts = impacts          # instrument_id -> price_impact
        self.markups = markups          # account_group_id -> spread_markup_default
        self.loaded = time.monotonic()


def _first(rows, pred):
    for r in rows:
        if pred(r):
            return r
    return None


def _resolve(snap: _Snapshot, inst_id, seg_id, user_id, group_id, owner) -> Tuple[Decimal, str]:
    """Same order as instrument_pricing.resolve_spread_config: account rule,
    account-type rule, then instrument / segment / all-symbols rules of the
    client's sub-broker (`owner`) followed by the platform's, then the
    account type's spread markup, else 0."""
    rows = snap.rules
    if user_id is not None:
        r = _first(rows, lambda r: r["scope"] == "user" and r["user_id"] == user_id and r["instrument_id"] == inst_id)
        if r is None:
            r = _first(rows, lambda r: r["scope"] == "user" and r["user_id"] == user_id and r["instrument_id"] is None)
        if r is not None:
            return r["value"], r["type"]
    if group_id is not None:
        r = _first(rows, lambda r: r["scope"] == "account_group" and r["user_id"] is None
                   and r["account_group_id"] == group_id and r["instrument_id"] == inst_id)
        if r is None:
            r = _first(rows, lambda r: r["scope"] == "account_group" and r["user_id"] is None
                       and r["account_group_id"] == group_id and r["instrument_id"] is None)
        if r is not None:
            return r["value"], r["type"]
    for o in ([owner, None] if owner is not None else [None]):
        r = _first(rows, lambda r: r["scope"] == "instrument" and r["user_id"] is None
                   and r["instrument_id"] == inst_id and r["owner"] == o)
        if r is not None:
            return r["value"], r["type"]
        if seg_id is not None:
            r = _first(rows, lambda r: r["scope"] == "segment" and r["user_id"] is None
                       and r["segment_id"] == seg_id and r["owner"] == o)
            if r is not None:
                return r["value"], r["type"]
        defaults = [r for r in rows if r["scope"] == "default" and r["instrument_id"] is None
                    and r["segment_id"] is None and r["user_id"] is None and r["owner"] == o]
        if defaults:
            # ORDER BY created_at DESC in Postgres puts NULL first.
            r = max(defaults, key=lambda r: r["created_at"].timestamp() if r["created_at"] else float("inf"))
            return r["value"], r["type"]
    if group_id is not None:
        m = snap.markups.get(group_id)
        if m is not None and m > 0:
            return m, "pips"
    return Decimal("0"), "pips"


def resolve_overrides(snap: _Snapshot, user_id: Optional[UUID], group_id: Optional[UUID],
                      owner: Optional[UUID] = None) -> Overrides:
    """Symbols where this account's own rule gives a different quote from the
    one it sees without it (its sub-broker's quote, else the broadcast)."""
    out: Overrides = {}
    for sym, (inst_id, seg_id, pip, digits) in snap.instruments.items():
        uv, ut = _resolve(snap, inst_id, seg_id, user_id, group_id, owner)
        imp = snap.impacts.get(inst_id, Decimal("0"))
        if uv <= 0 and imp <= 0:
            continue  # keep the quote it sees today
        bv, bt = _resolve(snap, inst_id, seg_id, None, None, owner)
        if imp == 0 and uv == bv and ut == bt:
            continue  # that quote already carries this spread
        out[sym] = (uv, ut, pip, digits, imp)
    return out


def adjust_quote(overrides: Overrides, symbol: str, bid, ask) -> Optional[Tuple[Decimal, Decimal]]:
    """The account's own (bid, ask) for `symbol` from the broadcast bid/ask,
    or None when it has no rule of its own for that symbol."""
    p = overrides.get((symbol or "").upper())
    if p is None or bid is None or ask is None:
        return None
    sv, st, pip, digits, imp = p
    b, a = Decimal(str(bid)), Decimal(str(ask))
    return symmetric_quote_from_mid((b + a) / Decimal("2"), sv, st, pip, digits, imp)


def rewrite_tick(overrides: Overrides, tick: dict) -> Optional[dict]:
    """A copy of a broadcast tick dict with the account's own quote, or None
    when the account has no rule of its own for that symbol."""
    q = adjust_quote(overrides, tick.get("symbol"), tick.get("bid"), tick.get("ask"))
    if q is None:
        return None
    out = dict(tick)
    out["bid"], out["ask"] = float(q[0]), float(q[1])
    if "spread" in out:
        out["spread"] = round(float(q[1] - q[0]), 8)
    return out


async def build_snapshot(db) -> _Snapshot:
    """Read every enabled spread rule, active instrument, price impact and
    account-type markup through `db`."""
    rules = [
        {
            "scope": (r.scope or "").lower(), "user_id": r.user_id,
            "account_group_id": r.account_group_id, "instrument_id": r.instrument_id,
            "segment_id": r.segment_id, "owner": getattr(r, "owner_admin_id", None),
            "value": Decimal(str(r.value or 0)),
            "type": (r.spread_type or "pips").lower(), "created_at": r.created_at,
        }
        for r in (await db.execute(
            select(SpreadConfig).where(SpreadConfig.is_enabled == True)  # noqa: E712
        )).scalars().all()
    ]
    instruments = {
        (i.symbol or "").strip().upper(): (
            i.id, i.segment_id, Decimal(str(i.pip_size or "0.0001")), int(i.digits or 5),
        )
        for i in (await db.execute(
            select(Instrument).where(Instrument.is_active == True)  # noqa: E712
        )).scalars().all()
    }
    impacts = {
        ic.instrument_id: Decimal(str(ic.price_impact or 0))
        for ic in (await db.execute(select(InstrumentConfig))).scalars().all()
        if ic.is_enabled and ic.price_impact
    }
    markups = {
        g.id: Decimal(str(g.spread_markup_default or 0))
        for g in (await db.execute(select(AccountGroup))).scalars().all()
    }
    return _Snapshot(rules, instruments, impacts, markups)


class UserSpreadCache:
    def __init__(self) -> None:
        self._snap: Optional[_Snapshot] = None
        self._lock = asyncio.Lock()
        self._by_key: Dict[tuple, Tuple[float, Overrides]] = {}
        self._acct: Dict[object, Tuple[float, Optional[UUID], Optional[UUID]]] = {}
        self._user_group: Dict[UUID, Tuple[float, Optional[UUID]]] = {}
        self._owner: Dict[UUID, Tuple[float, Optional[UUID]]] = {}
        self._seen_version: Optional[str] = None
        self._next_version_check = 0.0

    @staticmethod
    def enabled() -> bool:
        return bool(get_settings().USER_SPREAD_AT_EXECUTION)

    def clear(self) -> None:
        self._snap = None
        self._by_key.clear()
        self._acct.clear()
        self._user_group.clear()
        self._owner.clear()

    async def _sync_version(self) -> None:
        """Drop everything when tenant_quotes' version key moves (a sub-broker
        saved a spread, or a client moved to another sub-broker)."""
        now = time.monotonic()
        if now < self._next_version_check:
            return
        self._next_version_check = now + VERSION_CHECK_SEC
        try:
            from packages.common.src.redis_client import redis_client, TENANT_QUOTES_VERSION_KEY
            v = await redis_client.get(TENANT_QUOTES_VERSION_KEY)
        except Exception:
            return
        if v != self._seen_version:
            if self._seen_version is not None or v is not None:
                self.clear()
            self._seen_version = v

    async def _snapshot(self) -> _Snapshot:
        await self._sync_version()
        snap = self._snap
        if snap is not None and time.monotonic() - snap.loaded < TTL_SEC:
            return snap
        async with self._lock:
            snap = self._snap
            if snap is not None and time.monotonic() - snap.loaded < TTL_SEC:
                return snap
            async with AsyncSessionLocal() as db:
                self._snap = await build_snapshot(db)
            self._by_key.clear()
            return self._snap

    async def _owner_of(self, user_id: Optional[UUID]) -> Optional[UUID]:
        if user_id is None:
            return None
        hit = self._owner.get(user_id)
        if hit is not None and time.monotonic() - hit[0] < TTL_SEC:
            return hit[1]
        from packages.common.src.tenant_scope import client_owner_id
        async with AsyncSessionLocal() as db:
            owner = await client_owner_id(db, user_id)
        self._owner[user_id] = (time.monotonic(), owner)
        return owner

    async def for_user(self, user_id: Optional[UUID], group_id: Optional[UUID]) -> Overrides:
        if not self.enabled() or (user_id is None and group_id is None):
            return {}
        snap = await self._snapshot()
        owner = await self._owner_of(user_id)
        key = (user_id, group_id, owner)
        hit = self._by_key.get(key)
        if hit is not None and hit[0] >= snap.loaded:
            return hit[1]
        ov = resolve_overrides(snap, user_id, group_id, owner)
        self._by_key[key] = (snap.loaded, ov)
        return ov

    async def _account(self, *, account_id=None, account_number=None) -> Tuple[Optional[UUID], Optional[UUID]]:
        key = account_id or ("n", account_number)
        hit = self._acct.get(key)
        if hit is not None and time.monotonic() - hit[0] < TTL_SEC:
            return hit[1], hit[2]
        async with AsyncSessionLocal() as db:
            q = select(TradingAccount.user_id, TradingAccount.account_group_id)
            q = q.where(TradingAccount.id == account_id) if account_id else \
                q.where(TradingAccount.account_number == account_number)
            row = (await db.execute(q)).first()
        uid, gid = (row[0], row[1]) if row else (None, None)
        self._acct[key] = (time.monotonic(), uid, gid)
        return uid, gid

    async def for_account(self, account_id=None, *, account_number=None) -> Overrides:
        if not self.enabled():
            return {}
        uid, gid = await self._account(account_id=account_id, account_number=account_number)
        return await self.for_user(uid, gid)

    async def account_ids(self, account_id=None, *, account_number=None) -> Tuple[Optional[UUID], Optional[UUID]]:
        """(user_id, account_group_id) of a trading account, cached."""
        return await self._account(account_id=account_id, account_number=account_number)

    async def default_group(self, user_id: UUID) -> Optional[UUID]:
        """The account type a user trades on when it is unambiguous: their one
        live account type, else their one demo account type, else None."""
        hit = self._user_group.get(user_id)
        if hit is not None and time.monotonic() - hit[0] < TTL_SEC:
            return hit[1]
        async with AsyncSessionLocal() as db:
            rows = (await db.execute(
                select(TradingAccount.account_group_id, TradingAccount.is_demo)
                .where(TradingAccount.user_id == user_id, TradingAccount.is_active == True)  # noqa: E712
            )).all()
        live = {g for g, demo in rows if not demo and g is not None}
        demo = {g for g, d in rows if d and g is not None}
        gid = next(iter(live)) if len(live) == 1 else (next(iter(demo)) if not live and len(demo) == 1 else None)
        self._user_group[user_id] = (time.monotonic(), gid)
        return gid

    async def for_web_user(self, user_id: Optional[UUID]) -> Overrides:
        if not self.enabled() or user_id is None:
            return {}
        return await self.for_user(user_id, await self.default_group(user_id))


user_spread_cache = UserSpreadCache()


async def account_quote(db, user_id: Optional[UUID], account_group_id: Optional[UUID],
                        symbol: str, bid, ask) -> Tuple[Decimal, Decimal]:
    """(bid, ask) an account sees and trades at, from the broadcast bid/ask:
    its own per-account / per-account-type spread when it has one (flag on),
    otherwise its sub-broker's quote, which is the broadcast for platform
    clients (tenant_quotes.client_quote, unchanged)."""
    if user_id is not None and user_spread_cache.enabled():
        try:
            q = adjust_quote(await user_spread_cache.for_user(user_id, account_group_id), symbol, bid, ask)
            if q is not None:
                return q
        except Exception as exc:
            logger.warning("per-account spread unavailable for %s: %s", symbol, exc)
    from packages.common.src import tenant_quotes
    return await tenant_quotes.client_quote(db, user_id, symbol, bid, ask)
