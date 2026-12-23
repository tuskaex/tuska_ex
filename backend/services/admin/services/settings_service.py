"""Admin Settings Service — system settings CRUD."""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.models import SystemSetting
from packages.common.src.admin_schemas import SystemSettingOut, SystemSettingUpdate
from dependencies import write_audit_log

import uuid


async def list_settings(db: AsyncSession) -> list:
    result = await db.execute(select(SystemSetting).order_by(SystemSetting.key))
    settings = result.scalars().all()
    return [
        SystemSettingOut(
            key=s.key,
            value=s.value,
            description=s.description,
            updated_at=s.updated_at,
        )
        for s in settings
    ]


async def update_settings(
    body: SystemSettingUpdate,
    admin_id: uuid.UUID,
    ip_address: str | None,
    db: AsyncSession,
) -> dict:
    old_values = {}
    for key, value in body.settings.items():
        result = await db.execute(
            select(SystemSetting).where(SystemSetting.key == key)
        )
        setting = result.scalar_one_or_none()
        if setting:
            old_values[key] = setting.value
            setting.value = value
            setting.updated_by = admin_id
            setting.updated_at = datetime.utcnow()
        else:
            new_setting = SystemSetting(
                key=key,
                value=value,
                updated_by=admin_id,
            )
            db.add(new_setting)

    await write_audit_log(
        db, admin_id, "update_settings", "system_setting", None,
        old_values=old_values,
        new_values=body.settings,
        ip_address=ip_address,
    )
    await db.commit()

    # Invalidate the gateway's settings cache so it picks up new values immediately.
    # Admin's REDIS_URL is pinned to /1 (rate limits); gateway caches settings in /0,
    # so we must rewrite the db path to hit the right Redis logical database.
    try:
        import os
        import redis.asyncio as aioredis
        url = os.getenv("REDIS_URL", "redis://redis:6379/0")
        base = url.rsplit("/", 1)[0]
        r = aioredis.from_url(f"{base}/0")
        await r.delete("system_settings_cache")
        await r.close()
    except Exception:
        pass

    return {"message": f"{len(body.settings)} settings updated"}


# ── Sub-broker settings (tenant_settings) ────────────────────────────────

async def list_tenant_settings(db: AsyncSession, owner: uuid.UUID) -> list:
    """The settings a sub-broker may change, with their own value where set
    and the platform's otherwise."""
    from packages.common.src.models import TenantSetting
    from packages.common.src.settings_store import TENANT_OVERRIDABLE
    platform = {s.key: s for s in (await db.execute(
        select(SystemSetting).where(SystemSetting.key.in_(TENANT_OVERRIDABLE))
    )).scalars().all()}
    own = {t.key: t for t in (await db.execute(
        select(TenantSetting).where(TenantSetting.owner_admin_id == owner)
    )).scalars().all()}
    out = []
    for key in sorted(TENANT_OVERRIDABLE):
        row = own.get(key) or platform.get(key)
        if row is None:
            continue
        out.append(SystemSettingOut(
            key=key, value=row.value,
            description=("Your value" if key in own else "Platform value"),
            updated_at=row.updated_at,
        ))
    return out


async def update_tenant_settings(
    body: SystemSettingUpdate, admin_id: uuid.UUID, owner: uuid.UUID,
    ip_address: str | None, db: AsyncSession,
) -> dict:
    from fastapi import HTTPException
    from packages.common.src.models import TenantSetting
    from packages.common.src.settings_store import TENANT_OVERRIDABLE, TENANT_SWITCHES, tenant_cache_key
    unknown = sorted(set(body.settings) - TENANT_OVERRIDABLE)
    if unknown:
        raise HTTPException(status_code=400, detail=f"These settings are set by the platform: {', '.join(unknown)}")
    for key, value in body.settings.items():
        if key in TENANT_SWITCHES:
            if not isinstance(value, bool):
                raise HTTPException(status_code=400, detail=f"{key} must be on or off")
        else:
            try:
                if float(value) <= 0:
                    raise ValueError
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"{key} must be a positive number")
        row = (await db.execute(select(TenantSetting).where(
            TenantSetting.owner_admin_id == owner, TenantSetting.key == key,
        ))).scalar_one_or_none()
        if row:
            row.value, row.updated_by, row.updated_at = value, admin_id, datetime.utcnow()
        else:
            db.add(TenantSetting(owner_admin_id=owner, key=key, value=value, updated_by=admin_id))
    await write_audit_log(
        db, admin_id, "update_tenant_settings", "tenant_setting", None,
        new_values=body.settings, ip_address=ip_address,
    )
    await db.commit()
    try:
        import os
        import redis.asyncio as aioredis
        url = os.getenv("REDIS_URL", "redis://redis:6379/0")
        r = aioredis.from_url(f"{url.rsplit('/', 1)[0]}/0")
        await r.delete(tenant_cache_key(owner))
        await r.close()
    except Exception:
        pass
    return {"message": f"{len(body.settings)} settings updated"}
