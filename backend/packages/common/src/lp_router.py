"""A-book order routing to PrimeXM (true STP) through the PrimeXM hub.

When LP_ROUTING_ENABLED=true, every fill of a live (non-demo) account whose
user is book_type 'A' is first executed at PrimeXM via the hub's order API
(primexm-hub/orders.py: Market + Fill-or-Kill). The client is filled only if
PrimeXM fills, at PrimeXM's average price; if PrimeXM rejects, the client's
order / close is rejected too, so nothing is ever left unhedged.

Quantity sent = lots × instrument.contract_size (PrimeXM trades base units:
100000 = 1 standard FX lot, 100 = 1 lot of XAUUSD, 1 = 1 BTC / 1 index unit).

LPOutcomeUnknown means the hub got no final ExecutionReport in time: the order
MAY have filled at the LP. Callers must not retry it; admins are alerted to
reconcile against the LP account (hub journal: /opt/primexm-hub/data/orders.jsonl).
"""
from __future__ import annotations

import logging
import uuid
from decimal import Decimal
from typing import Optional
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings

logger = logging.getLogger("lp_router")


class LPRejected(Exception):
    """PrimeXM did not fill (or the order could not be sent). Nothing traded."""


class LPOutcomeUnknown(LPRejected):
    """No final answer from PrimeXM in time — the order may have filled."""


def routing_enabled() -> bool:
    s = get_settings()
    return bool(s.LP_ROUTING_ENABLED and s.LP_ROUTER_URL and s.LP_ROUTER_TOKEN)


async def should_route(db: AsyncSession, user_id, is_demo: bool) -> bool:
    """True if this fill must go to PrimeXM: routing on, live account, A-book user."""
    if is_demo or not routing_enabled() or user_id is None:
        return False
    from .models import User
    book = (await db.execute(select(User.book_type).where(User.id == user_id))).scalar_one_or_none()
    return (book or "B") == "A"


async def execute(
    *,
    symbol: str,
    side: str,
    lots: Decimal,
    contract_size: Optional[Decimal],
    purpose: str,
    ref: str = "",
) -> Decimal:
    """Send a market FOK order to PrimeXM and wait for the fill.
    Returns PrimeXM's average fill price. Raises LPRejected / LPOutcomeUnknown."""
    import httpx  # imported here so engines without httpx still import this module

    s = get_settings()
    side = side.value if hasattr(side, "value") else str(side)
    side = side.lower()
    qty = (Decimal(str(lots)) * Decimal(str(contract_size or 100000))).normalize()
    cl = f"TX{uuid.uuid4().hex[:22]}"
    payload = {
        "client_order_id": cl, "symbol": symbol.upper(), "side": side,
        "qty": format(qty, "f"), "purpose": purpose, "ref": ref,
    }
    # PrimeXM's exact name for the symbol, saved by market-data from the
    # pricing session's SecurityList (the hub has no pricing session).
    try:
        from .redis_client import redis_client
        pxm = await redis_client.hget("primexm:pxm_names", symbol.upper())
        if pxm:
            payload["pxm_symbol"] = pxm.decode() if isinstance(pxm, bytes) else str(pxm)
    except Exception as exc:
        logger.warning("LP: PrimeXM symbol name lookup failed for %s: %s", symbol, exc)
    try:
        async with httpx.AsyncClient(timeout=float(s.LP_ROUTING_TIMEOUT_SEC) + 5.0) as client:
            r = await client.post(
                s.LP_ROUTER_URL.rstrip("/") + "/orders", json=payload,
                headers={"Authorization": f"Bearer {s.LP_ROUTER_TOKEN}"},
            )
        data = r.json()
    except httpx.TimeoutException:
        logger.error("LP %s %s %s %s (%s): hub timed out — OUTCOME UNKNOWN", purpose, side, payload["qty"], symbol, cl)
        raise LPOutcomeUnknown(f"No answer from the liquidity provider in time (ref {cl}).")
    except Exception as exc:
        logger.error("LP %s %s %s %s (%s): hub unreachable: %s", purpose, side, payload["qty"], symbol, cl, exc)
        raise LPRejected("Liquidity provider is unavailable — please try again.") from exc

    status = data.get("status")
    if status == "filled" and data.get("avg_px"):
        px = Decimal(str(data["avg_px"]))
        logger.info("LP %s %s %s %s filled @ %s (%s)", purpose, side, payload["qty"], symbol, px, cl)
        return px
    if status == "unknown":
        logger.error("LP %s %s %s %s (%s): OUTCOME UNKNOWN", purpose, side, payload["qty"], symbol, cl)
        raise LPOutcomeUnknown(f"No final answer from the liquidity provider (ref {cl}).")
    text = data.get("text") or "rejected by the liquidity provider"
    logger.warning("LP %s %s %s %s rejected (%s): %s", purpose, side, payload["qty"], symbol, cl, text)
    raise LPRejected(f"Rejected by the liquidity provider: {text}")


async def close_hedge(db: AsyncSession, pos, lots=None, *, purpose: str) -> Optional[Decimal]:
    """Close a position's hedge at PrimeXM if it has one.

    Returns PrimeXM's close price, or None when the position is not hedged
    (nothing to do). Raises LPRejected / LPOutcomeUnknown like execute().
    Loads the instrument itself, so callers need not have it loaded.
    """
    if not getattr(pos, "lp_hedged", False):
        return None
    from .models import Instrument
    inst = (await db.execute(select(Instrument).where(Instrument.id == pos.instrument_id))).scalar_one()
    return await execute(
        symbol=inst.symbol, side=opposite(pos.side), lots=lots if lots is not None else pos.lots,
        contract_size=inst.contract_size, purpose=purpose, ref=str(pos.id),
    )


async def close_hedges_best_effort(db: AsyncSession, positions, *, purpose: str, about_user_id=None) -> None:
    """For administrative closes (kill switch, account deletion, PAMM closure)
    that must not be blocked: close every hedged position at PrimeXM, and if
    PrimeXM does not confirm, alert admins that the hedge is still open."""
    for pos in positions:
        if not getattr(pos, "lp_hedged", False):
            continue
        try:
            await close_hedge(db, pos, purpose=purpose)
        except LPRejected as exc:
            await alert_admins(
                "A-book hedge left open at PrimeXM",
                f"Position {pos.id} ({pos.lots} lots) was closed on the platform ({purpose}), but PrimeXM did "
                f"not confirm closing its hedge: {exc} Close it at PrimeXM manually.",
                about_user_id=about_user_id,
            )


async def alert_admins(title: str, message: str, about_user_id: Optional[UUID] = None) -> None:
    """Best-effort admin bell notification in its own session."""
    try:
        from .database import AsyncSessionLocal
        from .notify import notify_all_admins
        async with AsyncSessionLocal() as db:
            await notify_all_admins(db, title=title, message=message, notif_type="alert",
                                    action_url="/book", commit=True, about_user_id=about_user_id)
    except Exception as exc:
        logger.warning("LP admin alert failed: %s", exc)


def opposite(side) -> str:
    v = (side.value if hasattr(side, "value") else str(side)).lower()
    return "sell" if v == "buy" else "buy"
