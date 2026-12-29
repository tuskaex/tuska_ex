"""LP price receiver — accepts HMAC-signed price pushes from Corecen.

Corecen's price-distribution service POSTs batches of bid/ask ticks to
`/api/lp/prices/batch`. We verify the HMAC signature (same scheme used by
Corecen's broker clients), push the ticks onto a Redis list consumed by the
market-data service, and return 200.

Signature scheme (must match Corecen's generateSignature in
`price-distribution.service.ts`):

    message = METHOD + PATH + TIMESTAMP + BODY
    signature = HMAC_SHA256(apiSecret, message) hex

Required headers:
    X-API-Key     — must equal settings.CORECEN_LP_API_KEY
    X-Timestamp   — unix ms; must be within CORECEN_LP_TIMESTAMP_TOLERANCE_MS of now
    X-Signature   — hex HMAC-SHA256 of the message above

TuskaEx's PrimeXM hub (/opt/primexm-hub-tuskaex) holds only the trading
session. It sends its connection status every 5 s in a batch with no ticks
("lp"), stored for the admin panel's LP Connection page. While
CORECEN_LP_ENABLED is false that status is still accepted (HMAC-checked)
but any ticks are ignored: prices come from market-data's own PrimeXM feed.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Request

from packages.common.src.config import get_settings
from packages.common.src.redis_client import redis_client

router = APIRouter()
logger = logging.getLogger("lp-receiver")

LP_TICK_QUEUE = "lp:incoming_ticks"  # consumed by market-data CorecenLPFeed
LP_LAST_BATCH_AT_KEY = "lp:last_batch_at"  # monotonic heartbeat
LP_STATUS_KEY = "lp:status"  # JSON: the hub's PrimeXM connection status


def _verify(settings, method: str, path: str, timestamp: str, body: str, signature: str, api_key: str) -> bool:
    if not settings.CORECEN_LP_API_KEY or not settings.CORECEN_LP_API_SECRET:
        return False
    if not hmac.compare_digest(api_key, settings.CORECEN_LP_API_KEY):
        return False
    try:
        ts_ms = int(timestamp)
    except (TypeError, ValueError):
        return False
    now_ms = int(time.time() * 1000)
    if abs(now_ms - ts_ms) > settings.CORECEN_LP_TIMESTAMP_TOLERANCE_MS:
        return False

    message = f"{method.upper()}{path}{timestamp}{body}".encode("utf-8")
    expected = hmac.new(
        settings.CORECEN_LP_API_SECRET.encode("utf-8"),
        message,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


@router.post("/prices/batch")
async def receive_prices_batch(
    request: Request,
    x_api_key: str = Header(default="", alias="X-API-Key"),
    x_timestamp: str = Header(default="", alias="X-Timestamp"),
    x_signature: str = Header(default="", alias="X-Signature"),
):
    settings = get_settings()
    if not x_api_key or not x_timestamp or not x_signature:
        raise HTTPException(status_code=401, detail="Missing HMAC headers")

    raw = await request.body()
    body_str = raw.decode("utf-8") if raw else ""
    # Path must match what the sender signed. Corecen uses axios baseURL + '/api/lp/prices/batch';
    # when the gateway is mounted with prefix '/api/lp', request.url.path is that exact string.
    path = request.url.path

    if not _verify(
        settings,
        request.method,
        path,
        x_timestamp,
        body_str,
        x_signature,
        x_api_key,
    ):
        logger.warning("LP push rejected: bad HMAC (path=%s)", path)
        raise HTTPException(status_code=401, detail="Invalid signature")

    try:
        payload: Any = json.loads(body_str) if body_str else {}
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    if not isinstance(payload, dict):
        payload = {}

    status = payload.get("lp")
    if isinstance(status, dict):
        status["received_at_ms"] = int(time.time() * 1000)
        try:
            await redis_client.set(LP_STATUS_KEY, json.dumps(status), ex=600)
        except Exception as exc:  # status is informational only
            logger.debug("LP status store failed: %s", exc)

    if not settings.CORECEN_LP_ENABLED:
        # Prices come from market-data's own PrimeXM feed: pushed ticks are not used.
        return {"ok": True, "accepted": 0}

    ticks = payload.get("ticks")
    if not isinstance(ticks, list) or not ticks:
        return {"ok": True, "accepted": 0}

    accepted = 0
    pipe = redis_client.pipeline()
    for raw_tick in ticks:
        if not isinstance(raw_tick, dict):
            continue
        symbol = str(raw_tick.get("symbol") or "").strip().upper()
        try:
            bid = float(raw_tick.get("bid"))
            ask = float(raw_tick.get("ask"))
        except (TypeError, ValueError):
            continue
        if not symbol or bid <= 0 or ask <= 0 or ask < bid:
            continue

        ts_ms = raw_tick.get("timestamp")
        if isinstance(ts_ms, (int, float)) and ts_ms > 0:
            ts_num = float(ts_ms)
        else:
            ts_num = time.time() * 1000.0

        pipe.rpush(
            LP_TICK_QUEUE,
            json.dumps(
                {
                    "symbol": symbol,
                    "bid": bid,
                    "ask": ask,
                    "timestamp_ms": ts_num,
                    "source": str(raw_tick.get("source") or "CORECEN_LP"),
                }
            ),
        )
        accepted += 1

    if accepted:
        pipe.ltrim(LP_TICK_QUEUE, -100_000, -1)
        pipe.set(LP_LAST_BATCH_AT_KEY, str(int(time.time() * 1000)))
        await pipe.execute()

    return {"ok": True, "accepted": accepted}


@router.get("/health")
async def lp_health():
    return {"status": "ok", "service": "lp-receiver"}


# ── Active LP connection ────────────────────────────────────────────────
# The admin panel's LP Connection page decides which liquidity provider is
# active (lp_connections.is_active). On TuskaEx two services follow it:
#   • the PrimeXM hub (trading session) polls GET /active-config;
#   • market-data (pricing session) polls GET /active-pricing-config.
# Both are HMAC-signed like the price push (GET + path + timestamp + empty
# body) and return decrypted credentials, so besides the HMAC they only
# answer callers on this host or its Docker networks: a request that came
# through nginx (X-Forwarded-For / X-Real-IP set) is refused.
# Until the first LP is registered (empty table) both answer 503, so each
# service keeps the connection from its own server settings.

def _is_internal(request: Request) -> bool:
    import ipaddress
    if request.headers.get("x-forwarded-for") or request.headers.get("x-real-ip"):
        return False
    host = request.client.host if request.client else ""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private


async def _authorized_active_lp(request: Request, x_api_key: str, x_timestamp: str, x_signature: str):
    """The active LPConnection row (or None). Raises unless the caller is
    internal and signed, or when no LP is registered yet."""
    settings = get_settings()
    if not _is_internal(request):
        raise HTTPException(status_code=404, detail="Not found")
    if not _verify(settings, "GET", request.url.path, x_timestamp, "", x_signature, x_api_key):
        logger.warning("LP config request refused: bad HMAC (path=%s)", request.url.path)
        raise HTTPException(status_code=401, detail="Invalid signature")

    from sqlalchemy import func, select
    from packages.common.src.database import AsyncSessionLocal
    from packages.common.src.models import LPConnection

    async with AsyncSessionLocal() as db:
        if not await db.scalar(select(func.count()).select_from(LPConnection)):
            raise HTTPException(status_code=503, detail="No LP registered yet — keep the current connection")
        return (await db.execute(
            select(LPConnection).where(LPConnection.is_active.is_(True))
        )).scalars().first()


def _decrypt(row, field: str) -> str:
    from packages.common.src.lp_secrets import decrypt_secret
    try:
        return decrypt_secret(getattr(row, field))
    except Exception as exc:
        logger.error("LP config: cannot decrypt %s of %s: %s", field, row.name, exc)
        raise HTTPException(status_code=503, detail="LP credentials cannot be decrypted")


_NO_SESSION = {"enabled": False, "host": "", "port": 0, "sender_comp_id": "", "target_comp_id": "",
               "username": "", "password": "", "ssl": False}


@router.get("/active-config")
async def active_lp_config(
    request: Request,
    x_api_key: str = Header(default="", alias="X-API-Key"),
    x_timestamp: str = Header(default="", alias="X-Timestamp"),
    x_signature: str = Header(default="", alias="X-Signature"),
):
    """For the PrimeXM hub: the active LP's TRADING session. Its pricing
    session is reported as off, because on TuskaEx market-data holds it."""
    row = await _authorized_active_lp(request, x_api_key, x_timestamp, x_signature)
    if row is None:
        return {"active": None}
    trading = dict(_NO_SESSION, account="")
    if row.trading_enabled:
        trading = {
            "enabled": True, "host": row.trading_host, "port": row.trading_port,
            "sender_comp_id": row.trading_sender_comp_id, "target_comp_id": row.trading_target_comp_id,
            "username": row.trading_username, "password": _decrypt(row, "trading_password_enc"),
            "ssl": bool(row.trading_ssl), "account": row.trading_account or "",
        }
    return {"active": {"id": str(row.id), "name": row.name, "provider": row.provider,
                       "pricing": dict(_NO_SESSION), "trading": trading}}


@router.get("/active-pricing-config")
async def active_lp_pricing_config(
    request: Request,
    x_api_key: str = Header(default="", alias="X-API-Key"),
    x_timestamp: str = Header(default="", alias="X-Timestamp"),
    x_signature: str = Header(default="", alias="X-Signature"),
):
    """For market-data: the active LP's PRICING session (enabled false = no prices)."""
    row = await _authorized_active_lp(request, x_api_key, x_timestamp, x_signature)
    if row is None:
        return {"active": None}
    pricing = dict(_NO_SESSION)
    if row.pricing_enabled:
        pricing = {
            "enabled": True, "host": row.pricing_host, "port": row.pricing_port,
            "sender_comp_id": row.pricing_sender_comp_id, "target_comp_id": row.pricing_target_comp_id,
            "username": row.pricing_username, "password": _decrypt(row, "pricing_password_enc"),
            "ssl": bool(row.pricing_ssl),
        }
    return {"active": {"id": str(row.id), "name": row.name, "provider": row.provider, "pricing": pricing}}
