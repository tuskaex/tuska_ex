"""Per-tenant ownership of configuration rows (banks, account types, ...).

A white-label sub-broker is a users row with role='sub_admin'; their clients
carry users.assigned_admin_id = that id, and NULL means the platform. Config
tables that a sub-broker can manage carry an `owner_admin_id` column with the
same meaning: NULL = the platform's row, otherwise the sub-broker who owns it.

  * admin_owner_id(admin)          owner a staff member reads and writes as
  * client_owner_id(db, user_id)   owner whose config applies to a client
  * owned_by(column, owner_id)     SQL criterion for "rows of this owner"
"""
from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


def admin_owner_id(admin: Any) -> UUID | None:
    """A sub-broker (and their staff) manage the sub-broker's rows; platform
    staff manage the platform's (NULL)."""
    role = getattr(admin, "role", None)
    if role == "sub_admin":
        return admin.id
    if role == "tenant_staff":
        return getattr(admin, "assigned_admin_id", None)
    return None


async def client_owner_id(db: AsyncSession, user_id: UUID | None) -> UUID | None:
    """The sub-broker a client belongs to, or None for a platform client."""
    if user_id is None:
        return None
    from .models import User
    return (await db.execute(
        select(User.assigned_admin_id).where(User.id == user_id)
    )).scalar_one_or_none()


def owned_by(column: Any, owner_id: UUID | None) -> Any:
    return column.is_(None) if owner_id is None else column == owner_id
