"""Admin Account Type Service — CRUD for account groups."""
import uuid

from packages.common.src.tenant_scope import admin_owner_id, owned_by
from fastapi import HTTPException
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.models import AccountGroup, TradingAccount
from packages.common.src.admin_schemas import AccountTypeIn, AccountTypeOut
from dependencies import write_audit_log


async def _owned_group(db: AsyncSession, group_id: uuid.UUID, admin) -> AccountGroup:
    g = (await db.execute(select(AccountGroup).where(
        AccountGroup.id == group_id, owned_by(AccountGroup.owner_admin_id, admin_owner_id(admin)),
    ))).scalar_one_or_none()
    if not g:
        raise HTTPException(status_code=404, detail="Account type not found")
    return g


async def list_account_types(db: AsyncSession, admin) -> dict:
    result = await db.execute(
        select(AccountGroup)
        .where(owned_by(AccountGroup.owner_admin_id, admin_owner_id(admin)))
        .order_by(AccountGroup.name)
    )
    rows = result.scalars().all()
    # The caller's own clients only (platform pool, or this sub-broker's).
    from packages.common.src.models import User
    counts = dict((await db.execute(
        select(TradingAccount.account_group_id, func.count(TradingAccount.id))
        .join(User, User.id == TradingAccount.user_id)
        .where(owned_by(User.assigned_admin_id, admin_owner_id(admin)))
        .group_by(TradingAccount.account_group_id)
    )).all())
    return {
        "items": [
            AccountTypeOut(
                id=str(g.id),
                name=g.name,
                description=g.description,
                leverage_default=g.leverage_default or 100,
                spread_markup_default=g.spread_markup_default or 0,
                commission_default=g.commission_default or 0,
                minimum_deposit=g.minimum_deposit or 0,
                swap_free=bool(g.swap_free),
                is_demo=bool(g.is_demo),
                is_active=bool(g.is_active),
                created_at=g.created_at,
                accounts_count=int(counts.get(g.id, 0)),
            )
            for g in rows
        ]
    }


async def create_account_type(
    body: AccountTypeIn,
    admin,
    ip_address: str | None,
    db: AsyncSession,
) -> dict:
    admin_id = admin.id
    g = AccountGroup(
        owner_admin_id=admin_owner_id(admin),
        name=body.name.strip(),
        description=body.description,
        leverage_default=body.leverage_default,
        spread_markup_default=body.spread_markup_default,
        commission_default=body.commission_default,
        minimum_deposit=body.minimum_deposit,
        swap_free=body.swap_free,
        is_demo=body.is_demo,
        is_active=body.is_active,
    )
    db.add(g)
    await db.flush()
    await write_audit_log(
        db, admin_id, "create_account_type", "account_group", g.id,
        new_values={"name": body.name},
        ip_address=ip_address,
    )
    await db.commit()
    return {"message": "Account type created", "id": str(g.id)}


async def update_account_type(
    group_id: uuid.UUID,
    body: AccountTypeIn,
    admin,
    ip_address: str | None,
    db: AsyncSession,
) -> dict:
    admin_id = admin.id
    g = await _owned_group(db, group_id, admin)

    g.name = body.name.strip()
    g.description = body.description
    g.leverage_default = body.leverage_default
    g.spread_markup_default = body.spread_markup_default
    g.commission_default = body.commission_default
    g.minimum_deposit = body.minimum_deposit
    g.swap_free = body.swap_free
    g.is_demo = body.is_demo
    g.is_active = body.is_active

    await write_audit_log(
        db, admin_id, "update_account_type", "account_group", group_id,
        new_values={"name": body.name},
        ip_address=ip_address,
    )
    await db.commit()
    return {"message": "Account type updated"}


async def deactivate_account_type(
    group_id: uuid.UUID,
    admin,
    ip_address: str | None,
    db: AsyncSession,
) -> dict:
    admin_id = admin.id
    g = await _owned_group(db, group_id, admin)

    cnt_q = await db.execute(
        select(func.count()).select_from(TradingAccount).where(TradingAccount.account_group_id == group_id)
    )
    if int(cnt_q.scalar_one() or 0) > 0:
        raise HTTPException(
            status_code=400,
            detail="Cannot delete: trading accounts still use this type. Deactivate instead or reassign accounts.",
        )

    await db.delete(g)
    await write_audit_log(
        db, admin_id, "delete_account_type", "account_group", group_id,
        new_values={"deleted": True},
        ip_address=ip_address,
    )
    await db.commit()
    return {"message": "Account type deleted"}
