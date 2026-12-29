"""Admin → LP Connection: pick the active liquidity provider from a dropdown.

LPs themselves are added on the server (packages/common/src/lp_registry.py).
"""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.database import get_db
from packages.common.src.models import User
from dependencies import get_platform_admin
from services import lp_connection_service as svc

router = APIRouter(prefix="/lp-connections", tags=["LP Connection"])


@router.get("")
async def list_lp_connections(
    admin: User = Depends(get_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    return await svc.list_connections(db)


@router.post("/{lp_id}/activate")
async def activate_lp_connection(
    lp_id: str,
    request: Request,
    admin: User = Depends(get_platform_admin),
    db: AsyncSession = Depends(get_db),
):
    return await svc.activate_connection(db, lp_id, admin.id, svc.client_ip(request))
