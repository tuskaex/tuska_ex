"""Instruments API — List instruments, get current prices."""
import json as _json
import logging
import time as _time
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.database import get_db
from packages.common.src.redis_client import redis_client
from packages.common.src.schemas import InstrumentResponse, TickData
from packages.common.src.instrumentation import get_rate_limiter
from packages.common.src.config import get_settings
from packages.common.src.auth import get_optional_user_id
from packages.common.src import bars_store, infoway_history, yahoo_history
from ..services import instrument_service

router = APIRouter()
_limiter = get_rate_limiter()
_logger = logging.getLogger("gateway.instruments")

# TradingView resolution string → bar aggregator timeframe key
_TV_RESOLUTION_TO_TF: dict[str, str] = {
    "1": "1m", "5": "5m", "15": "15m", "30": "30m",
    "60": "1h", "240": "4h", "D": "1d", "1D": "1d",
}

# Resolution → Binance kline interval string
_TV_RESOLUTION_TO_BINANCE: dict[str, str] = {
    "1": "1m", "5": "5m", "15": "15m", "30": "30m",
    "60": "1h", "240": "4h", "D": "1d", "1D": "1d",
}

# Platform symbol → Binance REST pair (crypto only)
_BINANCE_PAIRS: dict[str, str] = {
    "BTCUSD": "BTCUSDT", "ETHUSD": "ETHUSDT", "LTCUSD": "LTCUSDT",
    "XRPUSD": "XRPUSDT", "SOLUSD": "SOLUSDT", "BNBUSD": "BNBUSDT",
    "DOGEUSD": "DOGEUSDT", "ADAUSD": "ADAUSDT",
}


async def _fetch_binance_klines(
    symbol: str, resolution: str, from_time: int, to_time: int,
) -> list[dict]:
    """Fetch historical klines from Binance public REST API (no key needed).

    Results are cached in Redis for 60s to avoid repeated API calls on chart
    pan/zoom, which makes subsequent loads instant.
    """
    import httpx

    pair = _BINANCE_PAIRS.get(symbol.upper())
    if not pair:
        return []

    tf = _TV_RESOLUTION_TO_BINANCE.get(resolution, "5m")

    # --- Check Redis cache first ---
    # The key carries the requested window: a scroll-back call (to_time set)
    # must never be answered from the cached newest window, or older history
    # never loads (filtering the newest 1000 bars to <= to_time returns nothing).
    cache_key = f"binance_cache:{symbol}:{tf}:{from_time or 0}:{to_time or 0}"
    try:
        cached = await redis_client.get(cache_key)
        if cached:
            all_bars: list[dict] = _json.loads(cached)
            # Filter by requested time range
            return [
                b for b in all_bars
                if (not from_time or b["time"] >= from_time)
                and (not to_time or b["time"] <= to_time)
            ]
    except Exception:
        pass

    # --- Fetch from Binance ---
    start_ms = from_time * 1000 if from_time else None
    end_ms = to_time * 1000 if to_time else None

    params: dict = {"symbol": pair, "interval": tf, "limit": 1000}
    if start_ms:
        params["startTime"] = start_ms
    if end_ms:
        params["endTime"] = end_ms

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get("https://api.binance.com/api/v3/klines", params=params)
            if resp.status_code != 200:
                _logger.warning("Binance klines HTTP %s for %s", resp.status_code, symbol)
                return []
            data = resp.json()
    except Exception as exc:
        _logger.warning("Binance klines fetch failed for %s: %s", symbol, exc)
        return []

    bars = []
    for k in data:
        bars.append({
            "time": int(k[0]) // 1000,
            "open": float(k[1]),
            "high": float(k[2]),
            "low": float(k[3]),
            "close": float(k[4]),
            "volume": float(k[5]),
        })

    # --- Cache in Redis (60s TTL) ---
    if bars:
        try:
            await redis_client.set(cache_key, _json.dumps(bars), ex=60)
        except Exception:
            pass

    return bars


@router.get("/", response_model=list[InstrumentResponse])
async def list_instruments(
    segment: str | None = None,
    active_only: bool = True,
    db: AsyncSession = Depends(get_db),
):
    return await instrument_service.list_instruments(
        segment=segment, active_only=active_only, db=db,
    )


@router.get("/market-status")
async def get_market_status(db: AsyncSession = Depends(get_db)):
    """Return market open/closed status for every active instrument.

    Clients should poll this every 60 s (or on page focus) to refresh
    the market-open state without spamming the server.
    """
    return await instrument_service.get_market_status(db=db)


@router.get("/market-status/{symbol}")
async def get_symbol_market_status(symbol: str, db: AsyncSession = Depends(get_db)):
    """Return market status for a single symbol."""
    return await instrument_service.get_symbol_market_status(symbol=symbol, db=db)


@router.get("/prices/all")
@_limiter.exempt
async def get_all_prices(
    user_id=Depends(get_optional_user_id),
    db: AsyncSession = Depends(get_db),
):
    """Static path before /{symbol}/price so it is never captured as a symbol.
    Exempt from rate limiting — clients poll this sub-second for live prices.
    A sub-broker's client gets their sub-broker's spread (tenant_quotes)."""
    prices = await instrument_service.get_all_prices()
    if user_id is not None:
        from packages.common.src import tenant_quotes
        from packages.common.src.user_spread import user_spread_cache, rewrite_tick as account_rewrite_tick
        # Own per-account spread first (USER_SPREAD_AT_EXECUTION), from the
        # broadcast tick; the rest get the sub-broker's quote as before.
        overrides = await user_spread_cache.for_web_user(user_id)
        own = {}
        if overrides:
            for i, p in enumerate(prices):
                r = account_rewrite_tick(overrides, p)
                if r is not None:
                    own[i] = r
        owner = await tenant_quotes.owner_of_user(db, user_id)
        if await tenant_quotes.owner_has_spreads(db, owner):
            prices = [p if i in own else await tenant_quotes.rewrite_tick(db, owner, p) for i, p in enumerate(prices)]
        prices = [own.get(i, p) for i, p in enumerate(prices)]
    return prices


@router.get("/{symbol}/price", response_model=TickData)
@_limiter.exempt
async def get_price(
    symbol: str,
    user_id=Depends(get_optional_user_id),
    db: AsyncSession = Depends(get_db),
):
    tick = await instrument_service.get_price(symbol=symbol)
    if user_id is not None:
        from packages.common.src import tenant_quotes
        from packages.common.src.user_spread import user_spread_cache, rewrite_tick as account_rewrite_tick
        own = account_rewrite_tick(await user_spread_cache.for_web_user(user_id), tick.model_dump())
        if own is not None:
            return TickData(**own)
        owner = await tenant_quotes.owner_of_user(db, user_id)
        if await tenant_quotes.owner_has_spreads(db, owner):
            data = await tenant_quotes.rewrite_tick(db, owner, tick.model_dump())
            tick = TickData(**data)
    return tick


async def _live_mid(sym: str) -> float | None:
    """Mid of the latest live tick in Redis, or None."""
    try:
        raw = await redis_client.get(f"tick:{sym}")
        if raw:
            t = _json.loads(raw)
            return (float(t["bid"]) + float(t["ask"])) / 2.0
    except Exception:
        pass
    return None


async def _fetch_history_source(sym: str, tf: str, resolution: str, end_ts: int | None) -> tuple[list[dict], bool]:
    """Pull historical bars from the market-data SOURCE for a (symbol, tf).
    Crypto → Binance (keyless, reliable); everything else → Infoway history,
    then Yahoo. `end_ts` (unix seconds) requests OLDER data ending there
    (scroll-back); None fetches the most-recent deep window (first-time seed).
    Returns (bars, overwrite): overwrite=False means the bars may only fill
    empty slots, never replace candles already stored."""
    result: list = []
    source_overwrites = True
    if sym in _BINANCE_PAIRS:
        # Binance uses from/to; for scroll-back cap the window at end_ts.
        result = await _fetch_binance_klines(sym, resolution, 0, int(end_ts or 0))
    else:
        key = getattr(get_settings(), "INFOWAY_API_KEY", "") or ""
        if key and infoway_history.infoway_supports(tf):
            if end_ts:
                result = await infoway_history.fetch_infoway_klines(key, sym, tf, count=500, end_ts=int(end_ts))
            else:
                result = await infoway_history.backfill_infoway(key, sym, tf, target_bars=2000)
        # No Infoway (e.g. live prices come from PrimeXM FIX, which has no
        # history API) → Yahoo, keyless. Futures-based symbols are shifted to
        # the live spot mid so history meets the live candle.
        if not result and yahoo_history.yahoo_supports(tf):
            from ..services import timescale_bars

            async def _mid_at(ts: int) -> float | None:
                return await timescale_bars.mid_at(sym, ts)

            # Closed bars only (Yahoo drops its forming/delayed ones itself).
            result = await yahoo_history.fetch_yahoo_bars(
                sym, tf, count=2000 if not end_ts else 500,
                end_ts=int(end_ts) if end_ts else None,
                live_mid_at=_mid_at, live_mid_now=await _live_mid(sym),
            )
            source_overwrites = False

    # Guaranteed fallback: build history from our OWN TimescaleDB tick feed when
    # the external source returns nothing (Binance geo-block / Infoway REST).
    # No external dependency — works for every symbol the feed has recorded.
    if not result:
        try:
            from ..services import timescale_bars
            result = await timescale_bars.aggregate_ticks_to_bars(sym, tf, count=2000, end_ts=end_ts)
            if result:
                _logger.info("bars: %d bars for %s %s aggregated from TimescaleDB ticks", len(result), sym, tf)
        except Exception as e:
            _logger.warning("timescale tick aggregation error for %s %s: %s", sym, tf, e)

    # Grid-snap EVERY provider result before it is merged/stored — kills the
    # "every candle doubled" bug when a provider serves part of a range on an
    # offset grid. Idempotent for already-aligned bars.
    if result:
        result = bars_store.grid_snap(result, bars_store.TF_SECONDS.get(tf, 300))
    return result, source_overwrites


@router.get("/{symbol}/bars")
@_limiter.exempt
async def get_bars(
    symbol: str,
    resolution: str = Query(default="5"),
    from_time: int = Query(default=0, alias="from"),
    to_time: int = Query(default=0, alias="to"),
    live: int = Query(default=0),
    db: AsyncSession = Depends(get_db),
):
    """OHLCV bars for the charting library, served from the durable `ohlc_bars`
    store so history is gap-free and the source is hit only for NEW/missing data.

    Flow:
      1. Persist the freshest live bars (Redis, fed by BarAggregator) into the
         store — forward-fill, idempotent (dedup on symbol,tf,ts).
      2. Only when the store can't satisfy the request (first time ever, or the
         caller scrolled older than we hold) fetch that range from the source
         (Infoway / Binance) and store it. Otherwise NO source call.
      3. Read the window from the store; append the in-progress bar for a live
         last candle.
    """
    tf = _TV_RESOLUTION_TO_TF.get(resolution, "5m")
    sym = symbol.upper()
    bar_sec = bars_store.TF_SECONDS.get(tf, 300)
    now_epoch = int(_time.time())

    # Realtime polls (?live=1) are pure reads — skip all backfill/writes; the
    # background persistence + normal history requests keep the store current.
    if not live:
        # 1. Deep backfill from the SOURCE when the store is short. This MUST run
        #    before the forward-fill below — otherwise the ~30 freshly-persisted
        #    live bars make `count` non-zero and the deep history never loads
        #    (the original bug: chart showed only the live candle). A Redis marker
        #    throttles retries so we never hammer the source when it's unavailable.
        try:
            count = await bars_store.bars_count(db, sym, tf)
            need: str | None = None
            if count < 100:
                marker = f"bars:bf:{sym}:{tf}"
                if not await redis_client.get(marker):
                    need = "initial"
                    await redis_client.set(marker, "1", ex=1800)  # retry at most every 30 min
            elif from_time:
                oldest = await bars_store.oldest_ts(db, sym, tf)
                if oldest is not None and from_time < oldest - bar_sec:
                    need = "older"
            # Tail-gap heal: stored history ends well before now (a feed hiccup
            # or downtime left a hole) → the chart shows a gap between the last
            # closed candle and the live one. Backfill the recent window from the
            # source so history connects to the live candle. Skipped when the
            # market is genuinely closed (that gap is expected). Throttled so a
            # burst of chart loads can't hammer the provider.
            if not need and count >= 100:
                is_closed = sym not in _BINANCE_PAIRS and bars_store.is_forex_market_closed(now_epoch)
                if not is_closed:
                    newest = await bars_store.newest_ts(db, sym, tf)
                    current_slot = (now_epoch // bar_sec) * bar_sec
                    # Gap of more than a couple of bars = a real hole, not just
                    # the still-forming current bar not yet persisted.
                    if newest is not None and newest < current_slot - (2 * bar_sec):
                        gap_marker = f"bars:gap:{sym}:{tf}"
                        if not await redis_client.get(gap_marker):
                            need = "gap"
                            await redis_client.set(gap_marker, "1", ex=300)  # at most every 5 min
            # Always backfill BEFORE answering. Serving the few stored bars and
            # backfilling in the background left a permanent hole: the charting
            # library never re-requests a range it already got an answer for,
            # so the history between its next (older) request and the few live
            # bars stayed empty until a page reload. The provider round-trip
            # (~1-3 s) happens once per symbol/timeframe.
            if need:
                end_ts = None
                if need == "older":
                    oldest = await bars_store.oldest_ts(db, sym, tf)
                    end_ts = (oldest - 1) if oldest else None
                src, overwrite = await _fetch_history_source(sym, tf, resolution, end_ts)
                _logger.info("bars backfill %s %s (%s): source returned %d bars", sym, tf, need, len(src))
                if src:
                    await bars_store.upsert_bars(db, sym, tf, src, overwrite=overwrite)
                    await db.commit()
        except Exception as e:
            _logger.warning("bars source backfill skipped for %s %s: %s", sym, tf, e)

        # 2. Forward-fill: persist the most recent completed bars from the live
        #    aggregator (Redis list is newest-first). Cheap + idempotent.
        try:
            fresh_raw: list = await redis_client.lrange(f"bars:{sym}:{tf}", 0, 29)
            fresh = []
            for raw in fresh_raw:
                try:
                    b = _json.loads(raw)
                    fresh.append({
                        "time": int(b.get("time", 0)),
                        "open": float(b["open"]), "high": float(b["high"]),
                        "low": float(b["low"]), "close": float(b["close"]),
                        "volume": float(b.get("volume", 0.0)),
                    })
                except Exception:
                    continue
            if fresh:
                await bars_store.upsert_bars(db, sym, tf, fresh)
                await db.commit()
        except Exception as e:
            _logger.debug("bars forward-fill skipped for %s %s: %s", sym, tf, e)

    # 3. Serve the requested window from the durable store. Enforce ONLY the
    #    upper (`to`) bound — NOT `from` as a hard floor. On a closed market the
    #    charting library asks for a window that starts after the last real bar
    #    (e.g. gold on a Saturday); flooring on `from` would return nothing and
    #    blank the chart. Returning the latest bars ≤ `to` keeps history visible,
    #    and `to` is what the library moves when the user pans back.
    # `to` is EXCLUSIVE in the charting library's protocol: returning the bar
    # AT `to` resends the oldest bar it already holds, which it rejects as a
    # time-order violation.
    bars = await bars_store.read_bars(db, sym, tf, None, (to_time - 1) if to_time else None, limit=5000)

    # Append the current in-progress bar so the last candle stays live.
    current_raw = await redis_client.get(f"bar:current:{sym}:{tf}")
    if current_raw:
        try:
            b = _json.loads(current_raw)
            bar_start = (now_epoch // bar_sec) * bar_sec
            if (not from_time or bar_start >= from_time) and (not to_time or bar_start < to_time):
                bars = [x for x in bars if x["time"] != bar_start]
                bars.append({
                    "time": bar_start,
                    "open": float(b["open"]), "high": float(b["high"]),
                    "low": float(b["low"]), "close": float(b["close"]),
                    "volume": float(b.get("volume", 0.0)),
                })
                bars.sort(key=lambda x: x["time"])
        except Exception:
            pass

    # Weekend strip (non-crypto): drop any bar a provider padded into the forex
    # weekend close (Fri 21:00 → Sun 22:00 UTC). Crypto trades 24/7 — never
    # stripped. Naturally-absent weekend gaps are unaffected (nothing to strip).
    if sym not in _BINANCE_PAIRS:
        bars = [b for b in bars if not bars_store.is_forex_market_closed(b["time"])]

    return {"s": "ok", "bars": bars, "noData": len(bars) == 0}
