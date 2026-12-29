"""LP Connection: choose which liquidity provider is active.

LPs are added by the technical team on the server (packages/common/src/
lp_registry.py). The admin panel lists them in a dropdown, and the one the
admin selects becomes the active LP. On TuskaEx two services follow it
within ~10 seconds:
  • market-data holds the PRICING session (its PrimeXM feed asks the gateway
    for the active LP and reconnects); status in Redis lp:pricing_status;
  • TuskaEx's PrimeXM hub holds the TRADING session (polls the gateway's
    /api/lp/active-config); status in Redis lp:status, sent by the hub.

Safety rules: the LP may not be switched while any open position is hedged
at the current LP — those must be closed at the same LP that opened them.
And an LP whose servers this host cannot reach is not activated: the
current LP's sessions would be dropped and the new ones could not log on.
"""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import time
import uuid
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.lp_registry import (
    PROVIDERS, LPRegistryError, open_hedged_positions, set_active,
)
from packages.common.src.models import LPConnection
from dependencies import write_audit_log
from services.book_service import _redis_prices  # Redis DB 0, where the gateway and market-data write

HUB_STATUS_KEY = "lp:status"               # the hub's trading-session status (gateway stores it)
PRICING_STATUS_KEY = "lp:pricing_status"   # market-data's pricing-session status
STATUS_FRESH_MS = 30_000                   # older than this → that service is not reporting


def client_ip(request) -> Optional[str]:
    """First valid address of X-Forwarded-For, else the socket peer."""
    raw = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if not raw and request.client:
        raw = request.client.host
    try:
        return str(ipaddress.ip_address(raw)) if raw else None
    except ValueError:
        return None


async def _status(key: str, stamp: str) -> dict:
    """A service's status JSON, or {} when missing or stale."""
    try:
        raw = await _redis_prices.get(key)
        data = json.loads(raw) if raw else {}
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    try:
        age = time.time() * 1000 - float(data.get(stamp) or 0)
    except (TypeError, ValueError):
        return {}
    return data if age < STATUS_FRESH_MS else {}


async def _hub_status() -> dict:
    return await _status(HUB_STATUS_KEY, "received_at_ms")


async def _pricing_status() -> dict:
    return await _status(PRICING_STATUS_KEY, "updated_at_ms")


async def _unreachable(host: str, port: int, timeout: float = 5.0) -> Optional[str]:
    """None if a TCP connection to host:port opens from this server, else why not.
    Only connects and closes: no FIX logon, no credentials sent."""
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except asyncio.TimeoutError:
        return f"{host}:{port} gave no answer in {timeout:g} s"
    except OSError as exc:
        return f"{host}:{port} refused ({exc.strerror or type(exc).__name__})"
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()
    return None


async def ensure_reachable(row: LPConnection) -> None:
    """Refuse an LP whose pricing or trading server cannot be reached from here.
    PrimeXM drops connections from addresses it has not whitelisted, so a new
    LP is unreachable until the LP allows the platform server's IP."""
    sides = [s for s in ("pricing", "trading") if getattr(row, f"{s}_enabled")]
    results = await asyncio.gather(*(
        _unreachable(getattr(row, f"{s}_host"), int(getattr(row, f"{s}_port") or 0)) for s in sides
    ))
    problems = [f"{s}: {r}" for s, r in zip(sides, results) if r]
    if problems:
        raise HTTPException(409, (
            f"Cannot activate {row.name}: its server cannot be reached from the platform server "
            f"({'; '.join(problems)}). Usually the LP has not yet whitelisted the platform "
            "server's IP address. The current LP stays active."
        ))


def _serialize(row: LPConnection, hub: dict, pricing: dict) -> dict:
    """What the dropdown shows — no usernames or passwords."""
    rid = str(row.id)
    pricing_here = pricing.get("lp_id") == rid
    trading_here = (hub.get("active_lp") or {}).get("id") == rid
    # "running": every session this LP has is held by the service that owns it.
    running = (pricing_here or not row.pricing_enabled) and (trading_here or not row.trading_enabled)
    return {
        "id": rid,
        "name": row.name,
        "provider_label": PROVIDERS.get(row.provider, row.provider),
        "is_active": bool(row.is_active),
        "activated_at": row.activated_at.isoformat() if row.activated_at else None,
        "pricing": {"enabled": bool(row.pricing_enabled), "sender_comp_id": row.pricing_sender_comp_id,
                    "host": row.pricing_host},
        "trading": {"enabled": bool(row.trading_enabled), "sender_comp_id": row.trading_sender_comp_id,
                    "host": row.trading_host},
        "live": {
            "running": bool(running and (pricing_here or trading_here)),
            "pricing_logged_on": bool(pricing_here and pricing.get("logged_on")),
            "trading_logged_on": bool(trading_here and hub.get("trading_logged_on")),
            "symbols_live": int(pricing.get("symbols_live") or 0) if pricing_here else 0,
            "error": (pricing.get("error") or "") if pricing_here else "",
        },
    }


async def list_connections(db: AsyncSession) -> dict:
    hub, pricing = await asyncio.gather(_hub_status(), _pricing_status())
    rows = (await db.execute(select(LPConnection).order_by(LPConnection.created_at))).scalars().all()
    active = next((r for r in rows if r.is_active), None)
    errors = []
    if pricing.get("error"):
        errors.append(f"price feed: {pricing['error']}")
    if hub.get("lp_config_error"):
        errors.append(f"trading hub: {hub['lp_config_error']}")
    return {
        "items": [_serialize(r, hub, pricing) for r in rows],
        "active_id": str(active.id) if active else None,
        "open_hedged_positions": await open_hedged_positions(db),
        "hub": {
            "reporting": bool(hub) and bool(pricing),
            "active_lp": hub.get("active_lp"),
            "config_source": hub.get("lp_config_source"),
            "config_error": "; ".join(errors),
        },
        "services": {
            "pricing": {"reporting": bool(pricing), "lp": pricing.get("name"),
                        "connection": pricing.get("connection") or "", "source": pricing.get("source")},
            "trading": {"reporting": bool(hub), "lp": (hub.get("active_lp") or {}).get("name"),
                        "source": hub.get("lp_config_source")},
        },
    }


async def activate_connection(db: AsyncSession, lp_id: str, admin_id, ip: Optional[str]) -> dict:
    try:
        row = await db.get(LPConnection, uuid.UUID(str(lp_id)))
    except ValueError:
        row = None
    if row is None:
        raise HTTPException(404, "LP not found")
    if row.is_active:
        return _serialize(row, *await asyncio.gather(_hub_status(), _pricing_status()))
    await ensure_reachable(row)
    try:
        previous = await set_active(db, row)
    except LPRegistryError as exc:
        raise HTTPException(409, str(exc))
    await write_audit_log(
        db, admin_id, "lp_connection_activated", "lp_connection", row.id,
        old_values={"active": previous.name if previous else None},
        new_values={"active": row.name}, ip_address=ip,
    )
    await db.commit()
    return _serialize(row, *await asyncio.gather(_hub_status(), _pricing_status()))
