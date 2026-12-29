import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.database import get_db
from dependencies import require_permission
from packages.common.src.models import User
from packages.common.src.admin_schemas import ModifyPositionRequest, ClosePositionRequest, CreateTradeRequest, BulkCreateTradeRequest, AdminModifyOrderRequest
from services import trade_service

router = APIRouter(prefix="/trades", tags=["Trades"])


@router.get("/positions")
async def list_positions(
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    status_filter: str = Query("open", alias="status"),
    # Optional per-user filter for the user-detail ledger page.
    # When omitted, the existing global list is returned.
    user_id: uuid.UUID | None = Query(None),
    admin: User = Depends(require_permission("trades.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await trade_service.list_positions(scope_admin=admin, 
        page=page, per_page=per_page, status_filter=status_filter,
        user_id=user_id, db=db,
    )


@router.get("/orders")
async def list_orders(
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    status_filter: str = Query("pending", alias="status"),
    admin: User = Depends(require_permission("trades.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await trade_service.list_orders(scope_admin=admin, 
        page=page, per_page=per_page, status_filter=status_filter, db=db,
    )


@router.get("/history")
async def list_trade_history(
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    user_id: uuid.UUID | None = Query(None),
    admin: User = Depends(require_permission("trades.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await trade_service.list_trade_history(scope_admin=admin, 
        page=page, per_page=per_page, user_id=user_id, db=db,
    )


@router.put("/position/{position_id}/modify")
async def modify_position(
    position_id: uuid.UUID,
    body: ModifyPositionRequest,
    request: Request,
    admin: User = Depends(require_permission("trades.modify", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await trade_service.modify_position(scope_admin=admin, 
        position_id=position_id, body=body, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )


@router.post("/position/{position_id}/close")
async def close_position(
    position_id: uuid.UUID,
    body: ClosePositionRequest,
    request: Request,
    admin: User = Depends(require_permission("trades.close", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await trade_service.close_position(scope_admin=admin, 
        position_id=position_id, body=body, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )


@router.put("/order/{order_id}")
async def modify_pending_order(
    order_id: uuid.UUID,
    body: AdminModifyOrderRequest,
    request: Request,
    admin: User = Depends(require_permission("trades.modify", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    """Edit a client's pending order (price, SL, TP, lots)."""
    return await trade_service.modify_pending_order(
        scope_admin=admin, order_id=order_id, body=body, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )


@router.delete("/order/{order_id}")
async def cancel_pending_order(
    order_id: uuid.UUID,
    request: Request,
    reason: str = Query(None),
    admin: User = Depends(require_permission("trades.close", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    """Delete (cancel) a client's pending order."""
    return await trade_service.cancel_pending_order(
        scope_admin=admin, order_id=order_id, admin_id=admin.id, reason=reason,
        ip_address=request.client.host if request.client else None, db=db,
    )


@router.get("/instruments")
async def list_instruments(
    search: str = Query(None),
    admin: User = Depends(require_permission("trades.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await trade_service.list_instruments(search=search, db=db)


@router.post("/create")
async def create_stealth_trade(
    body: CreateTradeRequest,
    request: Request,
    admin: User = Depends(require_permission("trades.create", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await trade_service.create_stealth_trade(scope_admin=admin, 
        body=body, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )


@router.post("/create-bulk")
async def create_stealth_trade_bulk(
    body: BulkCreateTradeRequest,
    request: Request,
    admin: User = Depends(require_permission("trades.create", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await trade_service.create_stealth_trade_bulk(
        scope_admin=admin, body=body, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )
