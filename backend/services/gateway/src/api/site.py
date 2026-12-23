"""Public data for a sub-broker's own website (served on their domain).

The website is a separate site from the platform's — see the trader app's
src/app/site — and shows the broker's real offer: the account types their
clients can open and live prices with the broker's own spread. Both answers
are for the broker who owns the requesting host; on any other host (the
platform's own, or an unknown domain) they are 404, so this never exposes
one broker's configuration on another's site.
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.database import get_db
from packages.common.src.models import AccountGroup, Instrument, InstrumentSegment, User
from ..services import instrument_service
from ..services.tenant_resolver import find_owner_by_host

router = APIRouter(prefix="/site", tags=["Broker website"])


async def _site_owner(request: Request, db: AsyncSession) -> User:
    owner = await find_owner_by_host(request, db)
    if owner is None or owner.role != "sub_admin" or not owner.website_enabled:
        raise HTTPException(status_code=404, detail="Not found")
    return owner


@router.get("/account-types")
async def site_account_types(request: Request, db: AsyncSession = Depends(get_db)):
    """The live account types this broker's clients are offered."""
    from packages.common.src.account_groups import groups_criterion
    owner = await _site_owner(request, db)
    rows = (await db.execute(
        select(AccountGroup).where(
            AccountGroup.is_active == True,  # noqa: E712
            AccountGroup.is_demo == False,  # noqa: E712
            await groups_criterion(db, owner.id, False),
        ).order_by(AccountGroup.minimum_deposit.asc(), AccountGroup.name.asc())
    )).scalars().all()
    return {"items": [{
        "name": g.name,
        "description": g.description or "",
        "is_cent": False,  # no cent (USC) account types on this platform
        "minimum_deposit": float(g.minimum_deposit or 0),
        "max_leverage": int(g.max_leverage or g.leverage_default or 100),
        "spread_markup": float(g.spread_markup_default or 0),
        "commission_per_lot": float(g.commission_default or 0),
        "commission_pct": float(g.commission_pct) if g.commission_pct is not None else None,
        "swap_free": bool(g.swap_free),
    } for g in rows]}


@router.get("/quotes")
async def site_quotes(request: Request, db: AsyncSession = Depends(get_db)):
    """Live bid/ask for the broker's instruments, at the broker's own spread."""
    from packages.common.src import tenant_quotes
    owner = await _site_owner(request, db)
    inst = (await db.execute(
        select(Instrument.symbol, Instrument.display_name, InstrumentSegment.name)
        .join(InstrumentSegment, Instrument.segment_id == InstrumentSegment.id, isouter=True)
        .where(Instrument.is_active == True)  # noqa: E712
    )).all()
    meta = {s.upper(): (dn or s, (seg or "other").lower()) for s, dn, seg in inst}
    out = []
    for tick in await instrument_service.get_all_prices():
        sym = (tick.get("symbol") or "").upper()
        if sym not in meta or tick.get("bid") is None or tick.get("ask") is None:
            continue
        t = await tenant_quotes.rewrite_tick(db, owner.id, tick)
        name, segment = meta[sym]
        out.append({"symbol": sym, "name": name, "segment": segment,
                    "bid": t["bid"], "ask": t["ask"]})
    out.sort(key=lambda q: (q["segment"], q["symbol"]))
    return {"items": out}
