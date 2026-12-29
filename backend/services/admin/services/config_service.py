"""Admin Config Service — charge, spread, swap bulk config management."""
import uuid
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.models import ChargeConfig, SpreadConfig, SwapConfig
from packages.common.src.redis_client import publish_instrument_config_reload
from packages.common.src.admin_schemas import (
    ChargeConfigOut, SpreadConfigOut, SwapConfigOut,
    BulkChargeUpdate, BulkSpreadUpdate, BulkSwapUpdate,
)
from instrument_service import build_admin_instrument_items, upsert_instrument_config
from dependencies import write_audit_log
from packages.common.src.models import AccountGroup, User
from packages.common.src.tenant_scope import owned_by


async def list_config_instruments(
    db: AsyncSession,
    search: str | None,
    segment: str | None,
    include_inactive: bool,
    owner=None,
) -> dict:
    return await build_admin_instrument_items(
        db, include_inactive=include_inactive, search=search, segment_filter=segment, owner=owner,
    )


async def _check_refs(db: AsyncSession, configs, owner) -> None:
    """A sub-broker's rows may only target their own clients and their own
    account types; otherwise one row would apply to other owners' clients."""
    if owner is None:
        return
    user_ids = {uuid.UUID(c.user_id) for c in configs if c.user_id}
    group_ids = {uuid.UUID(c.account_group_id) for c in configs if c.account_group_id}
    if user_ids:
        ok = set((await db.execute(select(User.id).where(
            User.id.in_(user_ids), User.assigned_admin_id == owner))).scalars().all())
        if user_ids - ok:
            raise HTTPException(status_code=400, detail="A rule targets a client outside your clients.")
    if group_ids:
        ok = set((await db.execute(select(AccountGroup.id).where(
            AccountGroup.id.in_(group_ids), AccountGroup.owner_admin_id == owner))).scalars().all())
        if group_ids - ok:
            raise HTTPException(status_code=400, detail="A rule targets an account type that isn't yours.")


async def update_instrument_config(
    instrument_id: uuid.UUID,
    body: dict,
    admin_id: uuid.UUID,
    ip_address: str | None,
    db: AsyncSession,
    owner=None,
) -> dict:
    try:
        inst = await upsert_instrument_config(
            db, instrument_id, body, admin_id, ip_address, owner=owner,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    await write_audit_log(
        db, admin_id, "update_instrument_config", "instrument", instrument_id,
        new_values=body, ip_address=ip_address,
    )
    await db.commit()
    await publish_instrument_config_reload()
    return {"message": f"{inst.symbol} config updated successfully"}


async def list_charges(db: AsyncSession, owner=None) -> list:
    result = await db.execute(
        select(ChargeConfig).where(owned_by(ChargeConfig.owner_admin_id, owner)).order_by(ChargeConfig.scope)
    )
    configs = result.scalars().all()
    return [
        ChargeConfigOut(
            id=str(c.id),
            scope=c.scope,
            segment_id=str(c.segment_id) if c.segment_id else None,
            instrument_id=str(c.instrument_id) if c.instrument_id else None,
            user_id=str(c.user_id) if c.user_id else None,
            account_group_id=str(c.account_group_id) if c.account_group_id else None,
            charge_type=c.charge_type,
            value=float(c.value or 0),
            is_enabled=c.is_enabled,
            created_at=c.created_at,
        )
        for c in configs
    ]


async def update_charges(
    body: BulkChargeUpdate,
    admin_id: uuid.UUID,
    ip_address: str | None,
    db: AsyncSession,
    owner=None,
) -> dict:
    await _check_refs(db, body.configs, owner)
    # Replace only the caller's own rows (a sub-broker's, or the platform's).
    await db.execute(delete(ChargeConfig).where(owned_by(ChargeConfig.owner_admin_id, owner)))

    for cfg in body.configs:
        new_cfg = ChargeConfig(
            owner_admin_id=owner,
            scope=cfg.scope,
            segment_id=uuid.UUID(cfg.segment_id) if cfg.segment_id else None,
            instrument_id=uuid.UUID(cfg.instrument_id) if cfg.instrument_id else None,
            user_id=uuid.UUID(cfg.user_id) if cfg.user_id else None,
            account_group_id=uuid.UUID(cfg.account_group_id) if cfg.account_group_id else None,
            charge_type=cfg.charge_type,
            value=Decimal(str(cfg.value)),
            is_enabled=cfg.is_enabled,
        )
        db.add(new_cfg)

    await write_audit_log(
        db, admin_id, "update_charges", "charge_config", None,
        new_values={"count": len(body.configs)}, ip_address=ip_address,
    )
    await db.commit()
    return {"message": f"{len(body.configs)} charge configs saved"}


async def list_spreads(db: AsyncSession, owner=None) -> list:
    result = await db.execute(
        select(SpreadConfig).where(owned_by(SpreadConfig.owner_admin_id, owner)).order_by(SpreadConfig.scope)
    )
    configs = result.scalars().all()
    return [
        SpreadConfigOut(
            id=str(c.id),
            scope=c.scope,
            segment_id=str(c.segment_id) if c.segment_id else None,
            instrument_id=str(c.instrument_id) if c.instrument_id else None,
            user_id=str(c.user_id) if c.user_id else None,
            account_group_id=str(c.account_group_id) if c.account_group_id else None,
            spread_type=c.spread_type,
            value=float(c.value or 0),
            is_enabled=c.is_enabled,
            created_at=c.created_at,
        )
        for c in configs
    ]


async def update_spreads(
    body: BulkSpreadUpdate,
    admin_id: uuid.UUID,
    ip_address: str | None,
    db: AsyncSession,
    owner=None,
) -> dict:
    await _check_refs(db, body.configs, owner)
    # Replace only the caller's own rows (a sub-broker's, or the platform's).
    await db.execute(delete(SpreadConfig).where(owned_by(SpreadConfig.owner_admin_id, owner)))

    for cfg in body.configs:
        new_cfg = SpreadConfig(
            owner_admin_id=owner,
            scope=cfg.scope,
            segment_id=uuid.UUID(cfg.segment_id) if cfg.segment_id else None,
            instrument_id=uuid.UUID(cfg.instrument_id) if cfg.instrument_id else None,
            user_id=uuid.UUID(cfg.user_id) if cfg.user_id else None,
            account_group_id=uuid.UUID(cfg.account_group_id) if cfg.account_group_id else None,
            spread_type=cfg.spread_type,
            value=Decimal(str(cfg.value)),
            is_enabled=cfg.is_enabled,
        )
        db.add(new_cfg)

    await write_audit_log(
        db, admin_id, "update_spreads", "spread_config", None,
        new_values={"count": len(body.configs)}, ip_address=ip_address,
    )
    await db.commit()
    await publish_instrument_config_reload()
    return {"message": f"{len(body.configs)} spread configs saved"}


async def list_swaps(db: AsyncSession, owner=None) -> list:
    result = await db.execute(
        select(SwapConfig).where(owned_by(SwapConfig.owner_admin_id, owner)).order_by(SwapConfig.scope)
    )
    configs = result.scalars().all()
    return [
        SwapConfigOut(
            id=str(c.id),
            scope=c.scope,
            segment_id=str(c.segment_id) if c.segment_id else None,
            instrument_id=str(c.instrument_id) if c.instrument_id else None,
            user_id=str(c.user_id) if c.user_id else None,
            account_group_id=str(c.account_group_id) if c.account_group_id else None,
            swap_long=float(c.swap_long or 0),
            swap_short=float(c.swap_short or 0),
            triple_swap_day=c.triple_swap_day if c.triple_swap_day is not None else 2,
            swap_free=c.swap_free or False,
            is_enabled=c.is_enabled,
            created_at=c.created_at,
        )
        for c in configs
    ]


async def update_swaps(
    body: BulkSwapUpdate,
    admin_id: uuid.UUID,
    ip_address: str | None,
    db: AsyncSession,
    owner=None,
) -> dict:
    await _check_refs(db, body.configs, owner)
    # Replace only the caller's own rows (a sub-broker's, or the platform's).
    await db.execute(delete(SwapConfig).where(owned_by(SwapConfig.owner_admin_id, owner)))

    for cfg in body.configs:
        new_cfg = SwapConfig(
            owner_admin_id=owner,
            scope=cfg.scope,
            segment_id=uuid.UUID(cfg.segment_id) if cfg.segment_id else None,
            instrument_id=uuid.UUID(cfg.instrument_id) if cfg.instrument_id else None,
            user_id=uuid.UUID(cfg.user_id) if cfg.user_id else None,
            account_group_id=uuid.UUID(cfg.account_group_id) if cfg.account_group_id else None,
            swap_long=Decimal(str(cfg.swap_long)),
            swap_short=Decimal(str(cfg.swap_short)),
            triple_swap_day=cfg.triple_swap_day,
            swap_free=cfg.swap_free,
            is_enabled=cfg.is_enabled,
        )
        db.add(new_cfg)

    await write_audit_log(
        db, admin_id, "update_swaps", "swap_config", None,
        new_values={"count": len(body.configs)}, ip_address=ip_address,
    )
    await db.commit()
    return {"message": f"{len(body.configs)} swap configs saved"}
