import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.database import get_db
from dependencies import require_permission, scope_user_ids, assert_row_in_scope, assert_user_in_scope
from packages.common.src.models import User, IBApplication, IBProfile, MasterAccount
from packages.common.src.tenant_scope import admin_owner_id
from packages.common.src.admin_schemas import (
    MLMConfigIn, UpdateIBCommissionIn, RejectIBIn, IBCommissionPlanIn,
)
from services import business_service

# A sub-broker sees and manages only the IB program, applications, referrals,
# commissions and copy masters among their own clients, and runs their own
# commission plans and MLM split. Every id route checks ownership (404).
router = APIRouter(prefix="/business", tags=["Business"])


def _scope(admin: User):
    # Every caller is held to their own pool: a sub-broker (and their staff)
    # to their clients, platform staff to the platform's own clients — a
    # sub-broker's clients are theirs alone (see dependencies.scope_filter).
    return scope_user_ids(admin)


async def _owner_in_scope(model, row_id, admin: User, db: AsyncSession, label: str) -> None:
    from fastapi import HTTPException
    if row_id is None:
        return
    row = await db.get(model, row_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    await assert_row_in_scope(admin, row.user_id, db)


@router.get("/ib/applications")
async def list_ib_applications(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    status_filter: str = Query(None, alias="status"),
    admin: User = Depends(require_permission("ib.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await business_service.list_ib_applications(
        page=page, per_page=per_page, status_filter=status_filter, db=db, scope_ids=_scope(admin),
    )


@router.post("/ib/applications/{app_id}/approve")
async def approve_ib_application(
    app_id: uuid.UUID,
    request: Request,
    admin: User = Depends(require_permission("ib.manage", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    await _owner_in_scope(IBApplication, app_id, admin, db, "Application")
    return await business_service.approve_ib_application(
        app_id=app_id, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )


@router.post("/ib/applications/{app_id}/reject")
async def reject_ib_application(
    app_id: uuid.UUID,
    request: Request,
    admin: User = Depends(require_permission("ib.manage", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    await _owner_in_scope(IBApplication, app_id, admin, db, "Application")
    return await business_service.reject_ib_application(
        app_id=app_id, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )


@router.get("/ib/agents")
async def list_ib_agents(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    admin: User = Depends(require_permission("ib.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await business_service.list_ib_agents(page=page, per_page=per_page, db=db, scope_ids=_scope(admin))


@router.put("/ib/agents/{agent_id}/commission")
async def update_ib_commission(
    agent_id: uuid.UUID,
    body: UpdateIBCommissionIn,
    request: Request,
    admin: User = Depends(require_permission("ib.manage", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    await _owner_in_scope(IBProfile, agent_id, admin, db, "IB")
    if body.commission_plan_id and body.commission_plan_id not in ('default', 'custom', 'null', ''):
        from fastapi import HTTPException
        from packages.common.src.models import IBCommissionPlan
        plan = await db.get(IBCommissionPlan, uuid.UUID(body.commission_plan_id))
        if plan is None or plan.owner_admin_id != admin_owner_id(admin):
            raise HTTPException(status_code=404, detail="Commission plan not found")
    return await business_service.update_ib_commission(
        agent_id=agent_id, body=body, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )


@router.post("/ib/agents/{agent_id}/reject")
async def reject_active_ib(
    agent_id: uuid.UUID,
    body: RejectIBIn,
    request: Request,
    admin: User = Depends(require_permission("ib.manage", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    await _owner_in_scope(IBProfile, agent_id, admin, db, "IB")
    return await business_service.reject_active_ib(
        agent_id=agent_id, body=body, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )


@router.get("/ib/commission-plans")
async def list_commission_plans(
    admin: User = Depends(require_permission("ib.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await business_service.list_commission_plans(db=db, owner=admin_owner_id(admin))


@router.post("/ib/commission-plans")
async def create_commission_plan(
    body: IBCommissionPlanIn,
    request: Request,
    admin: User = Depends(require_permission("ib.manage", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await business_service.create_commission_plan(
        body=body, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db, owner=admin_owner_id(admin),
    )


@router.put("/ib/commission-plans/{plan_id}")
async def update_commission_plan(
    plan_id: uuid.UUID,
    body: IBCommissionPlanIn,
    request: Request,
    admin: User = Depends(require_permission("ib.manage", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await business_service.update_commission_plan(
        plan_id=plan_id, body=body, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db, owner=admin_owner_id(admin),
    )


@router.delete("/ib/commission-plans/{plan_id}")
async def delete_commission_plan(
    plan_id: uuid.UUID,
    request: Request,
    admin: User = Depends(require_permission("ib.manage", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await business_service.delete_commission_plan(
        plan_id=plan_id, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db, owner=admin_owner_id(admin),
    )


@router.get("/mlm/config")
async def get_mlm_config(
    admin: User = Depends(require_permission("ib.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await business_service.get_mlm_config(db=db, owner=admin_owner_id(admin))


@router.put("/mlm/config")
async def update_mlm_config(
    body: MLMConfigIn,
    request: Request,
    admin: User = Depends(require_permission("ib.manage", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await business_service.update_mlm_config(
        body=body, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db, owner=admin_owner_id(admin),
    )


# ─── IB Hierarchy Management ──────────────────────────────────────────────

from pydantic import BaseModel as _BM

class _SetParentBody(_BM):
    parent_ib_id: str | None = None

class _MoveUserBody(_BM):
    new_ib_id: str


@router.get("/ib/tree")
async def get_ib_tree(
    ib_id: str | None = Query(None),
    admin: User = Depends(require_permission("ib.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    _id = uuid.UUID(ib_id) if ib_id else None
    await _owner_in_scope(IBProfile, _id, admin, db, "IB")
    return await business_service.get_ib_tree(ib_id=_id, db=db, scope_ids=_scope(admin))


@router.get("/ib/users/unassigned")
async def get_unassigned_users(
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    admin: User = Depends(require_permission("ib.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await business_service.get_unassigned_users(page=page, per_page=per_page, db=db, scope_ids=_scope(admin))


@router.get("/ib/agents/{agent_id}/referrals")
async def get_ib_referrals(
    agent_id: uuid.UUID,
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    admin: User = Depends(require_permission("ib.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    await _owner_in_scope(IBProfile, agent_id, admin, db, "IB")
    return await business_service.get_ib_referrals(ib_id=agent_id, page=page, per_page=per_page, db=db)


@router.get("/ib/agents/{agent_id}/commissions")
async def get_ib_commissions(
    agent_id: uuid.UUID,
    page: int = Query(1, ge=1),
    # Upper bound bumped to 2000 to support the PDF-export "fetch everything in
    # one shot" call. Pages of 20 are still the default for the on-screen table.
    per_page: int = Query(50, ge=1, le=2000),
    status_filter: str | None = Query(None, alias="status"),
    admin: User = Depends(require_permission("ib.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    await _owner_in_scope(IBProfile, agent_id, admin, db, "IB")
    return await business_service.get_ib_commissions(
        ib_id=agent_id, page=page, per_page=per_page,
        status_filter=status_filter, db=db,
    )


@router.put("/ib/agents/{agent_id}/parent")
async def set_parent_ib(
    agent_id: uuid.UUID,
    body: _SetParentBody,
    request: Request,
    admin: User = Depends(require_permission("ib.manage", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    parent_id = uuid.UUID(body.parent_ib_id) if body.parent_ib_id else None
    await _owner_in_scope(IBProfile, agent_id, admin, db, "IB")
    await _owner_in_scope(IBProfile, parent_id, admin, db, "Parent IB")
    return await business_service.set_parent_ib(
        ib_id=agent_id, parent_ib_id=parent_id, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )


@router.put("/ib/users/{user_id}/move")
async def move_user_to_ib(
    user_id: uuid.UUID,
    body: _MoveUserBody,
    request: Request,
    admin: User = Depends(require_permission("ib.manage", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    await assert_user_in_scope(admin, user_id, db)
    await _owner_in_scope(IBProfile, uuid.UUID(body.new_ib_id), admin, db, "IB")
    return await business_service.move_user_to_ib(
        user_id=user_id, new_ib_id=uuid.UUID(body.new_ib_id), admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )


# ─── Sub-Broker ───────────────────────────────────────────────────────────

@router.get("/sub-broker/applications")
async def list_sub_broker_applications(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    status_filter: str = Query(None, alias="status"),
    admin: User = Depends(require_permission("ib.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await business_service.list_sub_broker_applications(
        page=page, per_page=per_page, status_filter=status_filter, db=db, scope_ids=_scope(admin),
    )


@router.post("/sub-broker/applications/{app_id}/approve")
async def approve_sub_broker(
    app_id: uuid.UUID,
    request: Request,
    admin: User = Depends(require_permission("ib.manage", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    await _owner_in_scope(IBApplication, app_id, admin, db, "Application")
    return await business_service.approve_sub_broker(
        app_id=app_id, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )


@router.post("/sub-broker/applications/{app_id}/reject")
async def reject_sub_broker(
    app_id: uuid.UUID,
    request: Request,
    admin: User = Depends(require_permission("ib.manage", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    await _owner_in_scope(IBApplication, app_id, admin, db, "Application")
    return await business_service.reject_sub_broker(
        app_id=app_id, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )


@router.get("/sub-broker/agents")
async def list_sub_brokers(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    admin: User = Depends(require_permission("ib.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    return await business_service.list_sub_brokers(page=page, per_page=per_page, db=db, scope_ids=_scope(admin))


# ─── Copy-Trade Master Management ──────────────────────────────

@router.get("/masters")
async def list_masters(
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    admin: User = Depends(require_permission("ib.view", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    """List all copy-trade masters (signal_provider, pamm, mamm)."""
    return await business_service.list_masters(page=page, per_page=per_page, db=db, scope_ids=_scope(admin))


@router.delete("/masters/{master_id}")
async def delete_master(
    master_id: uuid.UUID,
    request: Request,
    admin: User = Depends(require_permission("ib.manage", tenant_safe=True)),
    db: AsyncSession = Depends(get_db),
):
    """Delete a copy-trade master. Closes all open copy positions, refunds
    allocation amounts to each follower's main wallet, and sweeps the master's
    trading account balance back to the master user's main wallet."""
    await _owner_in_scope(MasterAccount, master_id, admin, db, "Master")
    return await business_service.delete_master(
        master_id=master_id, admin_id=admin.id,
        ip_address=request.client.host if request.client else None, db=db,
    )
