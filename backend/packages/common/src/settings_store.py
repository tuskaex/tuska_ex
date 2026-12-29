"""System Settings Store — reads admin settings from DB with Redis caching."""
import json
import logging
from typing import Any

from .redis_client import redis_client

logger = logging.getLogger("settings-store")

CACHE_KEY = "system_settings_cache"
CACHE_TTL = 5


async def get_system_setting(key: str, default: Any = None) -> Any:
    try:
        cached = await redis_client.hget(CACHE_KEY, key)
        if cached is not None:
            try:
                return json.loads(cached)
            except (json.JSONDecodeError, TypeError):
                return cached
    except Exception:
        pass

    try:
        from .database import AsyncSessionLocal
        from .models import SystemSetting
        from sqlalchemy import select

        async with AsyncSessionLocal() as db:
            result = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
            setting = result.scalar_one_or_none()
            if setting:
                val = setting.value
                try:
                    await redis_client.hset(CACHE_KEY, key, json.dumps(val))
                    await redis_client.expire(CACHE_KEY, CACHE_TTL)
                except Exception:
                    pass
                return val
    except Exception as e:
        logger.error(f"Failed to read setting {key}: {e}")

    return default


# ── Per-sub-broker overrides ──────────────────────────────────────────────
# A sub-broker may set these for their own clients (tenant_settings). The
# effective value never loosens the platform's: switches are on only if both
# are on, maxima take the lower value, minima and risk levels the higher.
TENANT_SWITCHES = {"allow_new_registrations", "require_email_verification", "allow_deposits", "allow_withdrawals"}
TENANT_MAXIMA = {"max_open_trades", "max_pending_orders", "max_lot_size"}
TENANT_MINIMA = {"min_lot_size", "stop_out_level", "margin_call_level"}
TENANT_OVERRIDABLE = TENANT_SWITCHES | TENANT_MAXIMA | TENANT_MINIMA
TENANT_CACHE_TTL = 5
_MISSING = object()


def _as_bool(val) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.lower() in ("true", "1", "yes")
    return bool(val)


def tenant_cache_key(owner_id) -> str:
    return f"tenant_settings_cache:{owner_id}"


async def get_tenant_setting(owner_id, key: str):
    """A sub-broker's own value for `key`, or _MISSING."""
    ck = tenant_cache_key(owner_id)
    try:
        cached = await redis_client.hget(ck, key)
        if cached is not None:
            val = json.loads(cached)
            return _MISSING if val == {"__missing__": True} else val
    except Exception:
        pass
    val = _MISSING
    try:
        from .database import AsyncSessionLocal
        from .models import TenantSetting
        from sqlalchemy import select
        async with AsyncSessionLocal() as db:
            row = (await db.execute(select(TenantSetting.value).where(
                TenantSetting.owner_admin_id == owner_id, TenantSetting.key == key,
            ))).scalar_one_or_none()
            if row is not None:
                val = row
    except Exception as e:
        logger.error(f"Failed to read tenant setting {key} for {owner_id}: {e}")
        return _MISSING
    try:
        await redis_client.hset(ck, key, json.dumps({"__missing__": True} if val is _MISSING else val))
        await redis_client.expire(ck, TENANT_CACHE_TTL)
    except Exception:
        pass
    return val


async def _resolve_owner(user_id, owner_id):
    if owner_id is not None or user_id is None:
        return owner_id
    try:
        from .database import AsyncSessionLocal
        from .tenant_scope import client_owner_id
        async with AsyncSessionLocal() as db:
            return await client_owner_id(db, user_id)
    except Exception:
        return None


async def _effective(key: str, default, user_id=None, owner_id=None):
    platform_val = await get_system_setting(key, default)
    if key not in TENANT_OVERRIDABLE:
        return platform_val
    owner = await _resolve_owner(user_id, owner_id)
    if owner is None:
        return platform_val
    tenant_val = await get_tenant_setting(owner, key)
    if tenant_val is _MISSING or tenant_val is None:
        return platform_val
    try:
        if key in TENANT_SWITCHES:
            return _as_bool(platform_val) and _as_bool(tenant_val)
        if key in TENANT_MAXIMA:
            return min(float(platform_val), float(tenant_val))
        return max(float(platform_val), float(tenant_val))
    except (TypeError, ValueError):
        return platform_val


async def get_bool_setting(key: str, default: bool = False, *, user_id=None, owner_id=None) -> bool:
    """Platform value; for a sub-broker's client (user_id / owner_id) merged
    with the sub-broker's own value when the key is tenant-overridable."""
    return _as_bool(await _effective(key, default, user_id, owner_id))


async def get_float_setting(key: str, default: float = 0.0, *, user_id=None, owner_id=None) -> float:
    val = await _effective(key, default, user_id, owner_id)
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


async def get_int_setting(key: str, default: int = 0, *, user_id=None, owner_id=None) -> int:
    val = await _effective(key, default, user_id, owner_id)
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


async def invalidate_cache():
    try:
        await redis_client.delete(CACHE_KEY)
    except Exception:
        pass
