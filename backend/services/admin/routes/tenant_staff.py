"""A sub-broker's own staff (/team). Only the sub-broker manages them."""
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.database import get_db
from packages.common.src.models import User
from dependencies import require_permission
from services import tenant_staff_service as svc

router = APIRouter(prefix="/team", tags=["Team"])


async def _owner(admin: User = Depends(require_permission("staff.manage", tenant_safe=True))) -> User:
    # Staff never manage staff, and platform staff use /employees.
    if admin.role != "sub_admin":
        raise HTTPException(status_code=403, detail="Only the sub-broker can manage their team.")
    return admin


def _ip(request: Request):
    return request.client.host if request.client else None


@router.get("")
async def list_team(owner: User = Depends(_owner), db: AsyncSession = Depends(get_db)):
    return await svc.list_staff(db, owner.id)


@router.post("")
async def create_member(body: svc.StaffIn, request: Request, owner: User = Depends(_owner), db: AsyncSession = Depends(get_db)):
    return await svc.create_staff(db, owner, body, _ip(request))


@router.put("/{staff_id}")
async def update_member(staff_id: uuid.UUID, body: svc.StaffUpdate, request: Request,
                        owner: User = Depends(_owner), db: AsyncSession = Depends(get_db)):
    return await svc.update_staff(db, owner, staff_id, body, _ip(request))


@router.post("/{staff_id}/reset-password")
async def reset_password(staff_id: uuid.UUID, request: Request,
                         owner: User = Depends(_owner), db: AsyncSession = Depends(get_db)):
    return await svc.reset_staff_password(db, owner, staff_id, _ip(request))
