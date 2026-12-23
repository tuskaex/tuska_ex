"""Which account types (account_groups) a client can use.

account_groups.owner_admin_id: NULL = a platform type, otherwise the
sub-broker who owns it. A sub-broker who has defined any active type of a
kind (live or demo) replaces the platform's set for their clients; until
then their clients use the platform's types, as before per-sub-broker types
existed. Platform clients always use the platform's.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AccountGroup
from .tenant_scope import owned_by


async def group_owner_for(db: AsyncSession, owner_id: UUID | None, is_demo: bool) -> UUID | None:
    """The owner whose account types apply: the sub-broker's if they have any
    active type of this kind, else the platform (None)."""
    if owner_id is None:
        return None
    has_own = (await db.execute(
        select(AccountGroup.id).where(
            AccountGroup.owner_admin_id == owner_id,
            AccountGroup.is_demo == is_demo,
            AccountGroup.is_active == True,  # noqa: E712
        ).limit(1)
    )).scalar_one_or_none()
    return owner_id if has_own else None


async def groups_criterion(db: AsyncSession, owner_id: UUID | None, is_demo: bool):
    """SQL criterion: account types of `is_demo` kind a client of `owner_id` may use."""
    resolved = await group_owner_for(db, owner_id, is_demo)
    return owned_by(AccountGroup.owner_admin_id, resolved)


async def default_group(
    db: AsyncSession, owner_id: UUID | None, *, is_demo: bool,
    name: str | None = None,
) -> AccountGroup | None:
    """The account type to use when none was chosen: the one called `name` in
    the applicable set, else the first active one."""
    crit = await groups_criterion(db, owner_id, is_demo)
    base = [crit, AccountGroup.is_demo == is_demo, AccountGroup.is_active == True]  # noqa: E712
    if name:
        g = (await db.execute(
            select(AccountGroup).where(*base, AccountGroup.name == name).limit(1)
        )).scalar_one_or_none()
        if g:
            return g
    return (await db.execute(
        select(AccountGroup).where(*base).order_by(AccountGroup.created_at.asc()).limit(1)
    )).scalar_one_or_none()
