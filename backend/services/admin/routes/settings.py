from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.database import get_db
from dependencies import get_platform_admin, get_current_admin, EMPLOYEE_ROLE_PERMISSIONS, _owner_permissions
from packages.common.src.tenant_scope import admin_owner_id
from packages.common.src.models import User
from packages.common.src.admin_schemas import SystemSettingUpdate
from services import settings_service

router = APIRouter(prefix="/settings", tags=["Settings"])


async def _check_tenant_perm(admin: User, perm: str, db: AsyncSession) -> None:
    """A sub-broker needs the permission explicitly (settings.view / .edit)."""
    from fastapi import HTTPException
    from sqlalchemy import select
    from packages.common.src.models import Employee
    emp = (await db.execute(select(Employee).where(
        Employee.user_id == admin.id, Employee.is_active == True))).scalar_one_or_none()  # noqa: E712
    perms = set(EMPLOYEE_ROLE_PERMISSIONS.get(emp.role, set())) | set(emp.extra_permissions or []) if emp else set()
    if admin.role == "tenant_staff":
        perms &= await _owner_permissions(db, admin.assigned_admin_id)
    if perm not in perms:
        raise HTTPException(status_code=403, detail=f"Permission '{perm}' required")


# Platform staff manage the platform's settings (unchanged). A sub-broker sees
# and changes only the tenant-overridable ones, for their own clients.
@router.get("")
async def list_settings(
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    if admin.role in ("sub_admin", "tenant_staff"):
        await _check_tenant_perm(admin, "settings.view", db)
        return await settings_service.list_tenant_settings(db=db, owner=admin_owner_id(admin))
    await get_platform_admin(admin)
    return await settings_service.list_settings(db=db)


@router.put("")
async def update_settings(
    body: SystemSettingUpdate,
    request: Request,
    admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    ip = request.client.host if request.client else None
    if admin.role in ("sub_admin", "tenant_staff"):
        await _check_tenant_perm(admin, "settings.edit", db)
        return await settings_service.update_tenant_settings(
            body=body, admin_id=admin.id, owner=admin_owner_id(admin), ip_address=ip, db=db,
        )
    await get_platform_admin(admin)
    return await settings_service.update_settings(
        body=body,
        admin_id=admin.id,
        ip_address=ip,
        db=db,
    )
