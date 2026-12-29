"""A sub-broker's own staff (role 'tenant_staff').

Staff are users with role='tenant_staff' and assigned_admin_id = their
sub-broker, plus an employees row holding the permissions the sub-broker gave
them. They sign in on the sub-broker's admin panel, see exactly what their
sub-broker sees (dependencies.tenant_of), and can never hold a permission
their sub-broker doesn't (require_permission caps them on every request).
Only the sub-broker manages staff; staff cannot manage staff.
"""
from __future__ import annotations

import re
import secrets
import uuid
from datetime import datetime

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.auth import hash_password
from packages.common.src.models import Employee, User
from dependencies import TENANT_GRANTABLE_PERMISSIONS, _owner_permissions, write_audit_log

STAFF_ROLE = "tenant_staff"
# What a sub-broker may pass on: their own grants, minus managing staff.
NOT_FOR_STAFF = {"staff.manage"}
# Plain check: the admin-api image has no email-validator (EmailStr needs it).
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class StaffIn(BaseModel):
    email: str = Field(max_length=255)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(default="", max_length=100)
    password: str | None = Field(default=None, min_length=8, max_length=128)
    permissions: list[str] = Field(default_factory=list)

    @field_validator("email")
    @classmethod
    def _valid_email(cls, v: str) -> str:
        v = v.strip().lower()
        if not _EMAIL_RE.match(v):
            raise ValueError("Enter a valid email address")
        return v


class StaffUpdate(BaseModel):
    first_name: str | None = Field(default=None, max_length=100)
    last_name: str | None = Field(default=None, max_length=100)
    permissions: list[str] | None = None
    is_active: bool | None = None


async def _clean(db: AsyncSession, owner_id: uuid.UUID, perms: list[str]) -> list[str]:
    allowed = (await _owner_permissions(db, owner_id)) & TENANT_GRANTABLE_PERMISSIONS - NOT_FOR_STAFF
    clean = sorted({p.strip() for p in perms if p and p.strip()})
    extra = [p for p in clean if p not in allowed]
    if extra:
        raise HTTPException(status_code=400, detail=f"You can't give these permissions: {', '.join(extra)}")
    return clean


async def _staff_row(db: AsyncSession, owner_id: uuid.UUID, staff_id: uuid.UUID) -> tuple[User, Employee]:
    user = (await db.execute(select(User).where(
        User.id == staff_id, User.role == STAFF_ROLE, User.assigned_admin_id == owner_id,
    ))).scalar_one_or_none()
    emp = (await db.execute(select(Employee).where(Employee.user_id == staff_id))).scalar_one_or_none() if user else None
    if user is None or emp is None:
        raise HTTPException(status_code=404, detail="Staff member not found")
    return user, emp


def _out(u: User, e: Employee) -> dict:
    return {
        "id": str(u.id),
        "email": u.email,
        "first_name": u.first_name,
        "last_name": u.last_name,
        "is_active": bool(e.is_active) and u.status == "active",
        "permissions": sorted(e.extra_permissions or []),
        "created_at": u.created_at.isoformat() if u.created_at else None,
    }


async def list_staff(db: AsyncSession, owner_id: uuid.UUID) -> dict:
    rows = (await db.execute(
        select(User, Employee).join(Employee, Employee.user_id == User.id)
        .where(User.role == STAFF_ROLE, User.assigned_admin_id == owner_id)
        .order_by(User.created_at.asc())
    )).all()
    grantable = sorted((await _owner_permissions(db, owner_id)) & TENANT_GRANTABLE_PERMISSIONS - NOT_FOR_STAFF)
    return {"items": [_out(u, e) for u, e in rows], "grantable_permissions": grantable}


async def create_staff(db: AsyncSession, owner: User, body: StaffIn, ip: str | None) -> dict:
    email = body.email.strip().lower()
    if (await db.execute(select(User.id).where(User.email == email))).scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Email already in use")
    perms = await _clean(db, owner.id, body.permissions)
    raw_password = body.password or secrets.token_urlsafe(12)
    user = User(
        email=email, password_hash=hash_password(raw_password),
        first_name=body.first_name.strip(), last_name=(body.last_name or "").strip(),
        role=STAFF_ROLE, status="active", kyc_status="approved",
        assigned_admin_id=owner.id, created_by=owner.id, email_verified=True,
    )
    db.add(user)
    await db.flush()
    emp = Employee(user_id=user.id, role=STAFF_ROLE, is_active=True, extra_permissions=perms)
    db.add(emp)
    await write_audit_log(db, owner.id, "create_tenant_staff", "user", user.id,
                          new_values={"email": email, "permissions": perms}, ip_address=ip)
    await db.commit()
    return {**_out(user, emp), "password": raw_password}


async def update_staff(db: AsyncSession, owner: User, staff_id: uuid.UUID, body: StaffUpdate, ip: str | None) -> dict:
    user, emp = await _staff_row(db, owner.id, staff_id)
    old = {"permissions": sorted(emp.extra_permissions or []), "is_active": emp.is_active}
    if body.first_name is not None:
        user.first_name = body.first_name.strip()
    if body.last_name is not None:
        user.last_name = body.last_name.strip()
    if body.permissions is not None:
        emp.extra_permissions = await _clean(db, owner.id, body.permissions)
    if body.is_active is not None:
        emp.is_active = body.is_active
        user.status = "active" if body.is_active else "suspended"
    user.updated_at = datetime.utcnow()
    await write_audit_log(db, owner.id, "update_tenant_staff", "user", user.id, old_values=old,
                          new_values={"permissions": sorted(emp.extra_permissions or []), "is_active": emp.is_active},
                          ip_address=ip)
    await db.commit()
    return _out(user, emp)


async def reset_staff_password(db: AsyncSession, owner: User, staff_id: uuid.UUID, ip: str | None) -> dict:
    user, _ = await _staff_row(db, owner.id, staff_id)
    raw = secrets.token_urlsafe(12)
    user.password_hash = hash_password(raw)
    await write_audit_log(db, owner.id, "reset_tenant_staff_password", "user", user.id, ip_address=ip)
    await db.commit()
    return {"password": raw}
