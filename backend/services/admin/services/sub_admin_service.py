"""Sub-admin (white-label tenant) service — CRUD, pool assignment, impersonation.

A sub-admin is two rows:

  * `users`     — role='sub_admin', carrying created_by
  * `employees` — role='sub_admin', carrying the granted permission strings

The Employee row is not decoration: `require_permission` resolves permissions by
looking up an Employee by user_id, so a sub-admin without one can sign in and
then be refused everything. Both rows are created and deleted together.

Why not role='admin' like employee_service does: `require_permission` short-
circuits for 'admin'/'super_admin' (dependencies.ADMIN_BYPASS_ROLES), so a
sub-admin carrying that role would bypass every permission check and see every
tenant's clients. The whole feature rests on sub_admin being outside that tuple.
"""
import logging
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import select, func, update
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.auth import hash_password
from packages.common.src.models import User, Employee, TradingAccount
from packages.common.src.admin_schemas import PaginatedResponse
from dependencies import write_audit_log, EMPLOYEE_ROLE_PERMISSIONS

logger = logging.getLogger("admin.sub_admin_service")

SUB_ADMIN_ROLE = "sub_admin"


def _only_super_admin(admin: User) -> None:
    if admin.role != "super_admin":
        raise HTTPException(
            status_code=403, detail="Only super admins can manage sub-admins"
        )


def _full_name(user: User) -> str:
    return f"{user.first_name or ''} {user.last_name or ''}".strip()


async def _load_sub_admin(sub_admin_id: uuid.UUID, db: AsyncSession) -> User:
    result = await db.execute(
        select(User).where(User.id == sub_admin_id, User.role == SUB_ADMIN_ROLE)
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Sub-admin not found")
    return row


async def _employee_row(user_id: uuid.UUID, db: AsyncSession) -> Employee | None:
    result = await db.execute(select(Employee).where(Employee.user_id == user_id))
    return result.scalar_one_or_none()


async def _counts(user_id: uuid.UUID, db: AsyncSession) -> int:
    result = await db.execute(
        select(func.count())
        .select_from(User)
        .where(User.assigned_admin_id == user_id, User.role == "user")
    )
    return int(result.scalar() or 0)


async def _to_dto(row: User, db: AsyncSession) -> dict:
    # Local import mirrors assign_domain below — branding_service has no
    # dependency on this module, but the file's convention is to reach for it
    # inside the function rather than at import time.
    from services import branding_service as _b

    emp = await _employee_row(row.id, db)
    return {
        "id": str(row.id),
        # The tenant's public code, shown as the CODE column and used in their
        # ?ref= link. Minted at creation so the column is never blank.
        "code": row.public_code,
        "email": row.email,
        "full_name": _full_name(row),
        "first_name": row.first_name,
        "last_name": row.last_name,
        "phone": row.phone,
        "status": row.status,
        "permissions": sorted(set((emp.extra_permissions if emp else None) or [])),
        "default_permissions": sorted(EMPLOYEE_ROLE_PERMISSIONS.get(SUB_ADMIN_ROLE, set())),
        "is_active": bool(emp.is_active) if emp else False,
        "user_count": await _counts(row.id, db),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        # The same payload the tenant's own White-label page renders, computed
        # for THIS row rather than the caller's. Without it the super-admin had
        # no way to see the A records for a domain they had just assigned: the
        # guard in connect_domain sends them here, and assign_domain returned
        # only the DTO, so the records existed on the tenant's row and nothing
        # displayed them. Pure computation — no extra query per row.
        "domain": _b.domain_payload(row),
        # Whether anything would render as this tenant's brand. A domain and a
        # brand are separate rows of work and it is easy to finish the first
        # and think you are done: the domain goes live, resolves correctly, and
        # the site shows a letter tile because nobody uploaded a logo. Assigning
        # a domain moves ONLY the domain — the previous holder's logo stays
        # with the previous holder — which makes this especially easy to miss on
        # a reassignment. The domain form reads this to say so up front.
        "has_brand": bool(row.logo_url or row.brand_name),
        # The domain form's "website + trade subdomain" layout needs it on: with
        # it off the apex is not served at all (tenant_hosts.hostnames_for).
        "website_enabled": bool(row.website_enabled),
        "brand_name": row.brand_name,
        "logo_url": row.logo_url,
        "brand_color": row.brand_color,
        "admin_color": row.admin_color,
        "client_features": _client_features(row),
    }


# Client-facing features a broker's clients can have switched off. Must match
# gateway/src/api/brokers.py CLIENT_FEATURES (the gateway enforces them).
CLIENT_FEATURES = ("deposits", "withdrawals", "transfers", "copy_trading", "ib_program")


def _client_features(row: User) -> dict[str, bool]:
    raw = row.client_features if isinstance(row.client_features, dict) else {}
    return {f: raw.get(f) is not False for f in CLIENT_FEATURES}


async def update_client_features(
    *, sub_admin_id: uuid.UUID, features: dict[str, bool],
    admin: User, ip_address: str | None, db: AsyncSession,
) -> dict:
    _only_super_admin(admin)
    unknown = sorted(set(features) - set(CLIENT_FEATURES))
    if unknown:
        raise HTTPException(status_code=400, detail=f"Unknown feature(s): {', '.join(unknown)}")
    sub = await _load_sub_admin(sub_admin_id, db)
    old = _client_features(sub)
    new = {**old, **{k: bool(v) for k, v in features.items()}}
    # Store only what is OFF, so a feature added later defaults to on.
    sub.client_features = {k: False for k, v in new.items() if not v} or None
    await write_audit_log(
        db, admin.id, "update_sub_admin_client_features", "sub_admin", sub.id,
        old_values={"client_features": old}, new_values={"client_features": new},
        ip_address=ip_address,
    )
    await db.commit()
    return await _to_dto(sub, db)


# ─── Read ────────────────────────────────────────────────────────────────

async def list_sub_admins(
    *, page: int, per_page: int, search: str | None,
    status_filter: str | None, admin: User, db: AsyncSession,
) -> PaginatedResponse:
    _only_super_admin(admin)

    query = select(User).where(User.role == SUB_ADMIN_ROLE)
    if search:
        term = f"%{search}%"
        # Search the columns the list actually shows, so typing what you can see
        # finds the row — code and mobile included, not just name and email.
        query = query.where(
            func.lower(User.email).ilike(term.lower())
            | User.first_name.ilike(term)
            | User.last_name.ilike(term)
            | User.public_code.ilike(term.upper())
            | User.phone.ilike(term)
        )
    if status_filter:
        query = query.where(User.status == status_filter)

    count_q = select(func.count()).select_from(query.subquery())
    total = int((await db.execute(count_q)).scalar() or 0)

    rows = (
        await db.execute(
            query.order_by(User.created_at.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
        )
    ).scalars().all()

    return PaginatedResponse(
        items=[await _to_dto(r, db) for r in rows],
        total=total, page=page, per_page=per_page,
    )


async def get_sub_admin(*, sub_admin_id: uuid.UUID, admin: User, db: AsyncSession) -> dict:
    _only_super_admin(admin)
    return await _to_dto(await _load_sub_admin(sub_admin_id, db), db)


async def list_assigned_users(
    *, sub_admin_id: uuid.UUID, page: int, per_page: int,
    admin: User, db: AsyncSession,
) -> PaginatedResponse:
    _only_super_admin(admin)
    await _load_sub_admin(sub_admin_id, db)

    query = select(User).where(
        User.assigned_admin_id == sub_admin_id, User.role == "user"
    )
    total = int((await db.execute(
        select(func.count()).select_from(query.subquery())
    )).scalar() or 0)

    rows = (await db.execute(
        query.order_by(User.created_at.desc())
        .offset((page - 1) * per_page).limit(per_page)
    )).scalars().all()

    return PaginatedResponse(
        items=[{
            "id": str(u.id),
            "email": u.email,
            "full_name": _full_name(u),
            "status": u.status,
            "kyc_status": u.kyc_status,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        } for u in rows],
        total=total, page=page, per_page=per_page,
    )


async def pool_report(*, sub_admin_id: uuid.UUID, admin: User, db: AsyncSession) -> dict:
    """Aggregate over the tenant's clients: headcount and money under management."""
    _only_super_admin(admin)
    sub = await _load_sub_admin(sub_admin_id, db)

    client_ids = (await db.execute(
        select(User.id).where(
            User.assigned_admin_id == sub_admin_id, User.role == "user"
        )
    )).scalars().all()

    totals = {"balance": Decimal("0"), "equity": Decimal("0"), "margin_used": Decimal("0")}
    account_count = 0
    if client_ids:
        rows = (await db.execute(
            select(TradingAccount).where(TradingAccount.user_id.in_(client_ids))
        )).scalars().all()
        account_count = len(rows)
        for a in rows:
            totals["balance"] += a.balance or Decimal("0")
            totals["equity"] += a.equity or Decimal("0")
            totals["margin_used"] += a.margin_used or Decimal("0")

    return {
        "sub_admin_id": str(sub.id),
        "full_name": _full_name(sub),
        "client_count": len(client_ids),
        "account_count": account_count,
        "total_balance": float(totals["balance"]),
        "total_equity": float(totals["equity"]),
        "total_margin_used": float(totals["margin_used"]),
    }


# ─── Write ───────────────────────────────────────────────────────────────

def _clean_tenant_permissions(permissions: list[str] | None) -> list[str]:
    """Deduplicate and validate a tenant's permission list against
    TENANT_GRANTABLE_PERMISSIONS; refuse anything outside it."""
    from dependencies import TENANT_GRANTABLE_PERMISSIONS
    clean = sorted({str(p).strip() for p in (permissions or []) if str(p).strip()})
    unknown = [p for p in clean if p not in TENANT_GRANTABLE_PERMISSIONS]
    if unknown:
        raise HTTPException(
            status_code=400,
            detail=f"These permissions can't be given to a sub-broker: {', '.join(unknown)}",
        )
    return clean


async def create_sub_admin(
    *, email: str, password: str, first_name: str | None, last_name: str | None,
    phone: str | None, permissions: list[str],
    admin: User, ip_address: str | None, db: AsyncSession,
    brand_name: str | None = None, brand_color: str | None = None,
    admin_color: str | None = None,
) -> dict:
    from services.branding_service import normalize_brand_color

    _only_super_admin(admin)
    # Validate before anything is written, so a bad colour never leaves a
    # half-created tenant behind.
    brand_color = normalize_brand_color(brand_color)
    admin_color = normalize_brand_color(admin_color)
    brand_name = (brand_name or "").strip()[:80] or None

    email = (email or "").strip().lower()
    existing = (await db.execute(
        select(User).where(func.lower(User.email) == email)
    )).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=400, detail="Email already registered")

    # Mobile is optional, but if given it must be a real number — a tenant is
    # contacted on it, and "9876" silently stored helps nobody.
    phone = (phone or "").strip() or None
    if phone:
        digits = re.sub(r"\D", "", phone)
        if not (7 <= len(digits) <= 15):
            raise HTTPException(
                status_code=400,
                detail="Enter a valid mobile number (7–15 digits).",
            )

    user = User(
        email=email,
        password_hash=hash_password(password),
        first_name=(first_name or "").strip(),
        last_name=(last_name or "").strip(),
        phone=phone,
        role=SUB_ADMIN_ROLE,
        status="active",
        # Staff never go through KYC; leaving this 'pending' would surface the
        # tenant in the admin KYC queue.
        kyc_status="approved",
        email_verified=True,
        created_by=admin.id,
        brand_name=brand_name,
        brand_color=brand_color,
        admin_color=admin_color,
        # Every broker gets their own website from the start. With it off by
        # default their domain opened straight on the login page until
        # someone found the switch, which kept happening with new brokers.
        # It can still be turned off in their Website panel.
        website_enabled=True,
    )
    db.add(user)
    await db.flush()
    from services.branding_service import next_website_seed
    user.website_seed = await next_website_seed(db)

    # Allocate the public code now. Retry on the (vanishingly unlikely) clash
    # rather than surfacing an IntegrityError from the unique index.
    for _ in range(8):
        candidate = f"ADM{secrets.randbelow(90000000) + 10000000}"
        clash = (await db.execute(
            select(User.id).where(User.public_code == candidate)
        )).scalar_one_or_none()
        if clash is None:
            user.public_code = candidate
            break
    else:
        # Every broker needs its code: it is how the mobile app lists them and
        # how signups are attributed. Fail loudly instead of saving one without.
        raise HTTPException(status_code=500, detail="Could not allocate a broker code; please retry.")

    clean = _clean_tenant_permissions(permissions)
    db.add(Employee(user_id=user.id, role=SUB_ADMIN_ROLE, is_active=True,
                    extra_permissions=clean))
    await db.flush()

    await write_audit_log(
        db, admin.id, "create_sub_admin", "sub_admin", user.id,
        new_values={"email": email, "permissions": clean,
                    "brand_name": brand_name, "brand_color": brand_color,
                    "admin_color": admin_color},
        ip_address=ip_address,
    )
    await db.commit()
    return await _to_dto(user, db)


async def update_sub_admin(
    *, sub_admin_id: uuid.UUID, first_name: str | None, last_name: str | None,
    phone: str | None, admin: User, ip_address: str | None, db: AsyncSession,
) -> dict:
    _only_super_admin(admin)
    sub = await _load_sub_admin(sub_admin_id, db)

    old = {"first_name": sub.first_name, "last_name": sub.last_name, "phone": sub.phone}
    if first_name is not None:
        sub.first_name = first_name.strip()
    if last_name is not None:
        sub.last_name = last_name.strip()
    if phone is not None:
        sub.phone = phone.strip() or None

    await write_audit_log(
        db, admin.id, "update_sub_admin", "sub_admin", sub.id,
        old_values=old,
        new_values={"first_name": sub.first_name, "last_name": sub.last_name,
                    "phone": sub.phone},
        ip_address=ip_address,
    )
    await db.commit()
    return await _to_dto(sub, db)


async def update_permissions(
    *, sub_admin_id: uuid.UUID, permissions: list[str],
    admin: User, ip_address: str | None, db: AsyncSession,
) -> dict:
    _only_super_admin(admin)
    sub = await _load_sub_admin(sub_admin_id, db)
    emp = await _employee_row(sub.id, db)
    if emp is None:
        raise HTTPException(status_code=404, detail="Sub-admin permission row missing")

    old = sorted(set(emp.extra_permissions or []))
    clean = _clean_tenant_permissions(permissions)
    emp.extra_permissions = clean

    await write_audit_log(
        db, admin.id, "update_sub_admin_permissions", "sub_admin", sub.id,
        old_values={"permissions": old}, new_values={"permissions": clean},
        ip_address=ip_address,
    )
    await db.commit()
    return await _to_dto(sub, db)




async def set_blocked(
    *, sub_admin_id: uuid.UUID, blocked: bool,
    admin: User, ip_address: str | None, db: AsyncSession,
) -> dict:
    """Block/unblock. Flips both rows: `users.status` stops the login, and
    `employees.is_active` stops permission resolution — leaving either alone
    would half-disable the account in a way that is hard to reason about."""
    _only_super_admin(admin)
    sub = await _load_sub_admin(sub_admin_id, db)
    emp = await _employee_row(sub.id, db)

    old = sub.status
    sub.status = "blocked" if blocked else "active"
    if emp is not None:
        emp.is_active = not blocked

    await write_audit_log(
        db, admin.id, "block_sub_admin" if blocked else "unblock_sub_admin",
        "sub_admin", sub.id,
        old_values={"status": old}, new_values={"status": sub.status},
        ip_address=ip_address,
    )
    await db.commit()
    return await _to_dto(sub, db)


async def reset_password(
    *, sub_admin_id: uuid.UUID, new_password: str,
    admin: User, ip_address: str | None, db: AsyncSession,
) -> dict:
    _only_super_admin(admin)
    sub = await _load_sub_admin(sub_admin_id, db)
    sub.password_hash = hash_password(new_password)

    # The password itself never reaches the audit log.
    await write_audit_log(
        db, admin.id, "reset_sub_admin_password", "sub_admin", sub.id,
        new_values={"email": sub.email}, ip_address=ip_address,
    )
    await db.commit()
    return {"message": "Password reset", "sub_admin_id": str(sub.id)}


async def _retire_tenant_staff(sub_id: uuid.UUID, db: AsyncSession) -> None:
    """A retiring sub-broker's own staff lose panel access: suspended and
    deactivated, and kept linked to the sub-broker so they never turn into
    platform clients when the sub-broker's clients are released."""
    staff_ids = (await db.execute(
        select(User.id).where(User.assigned_admin_id == sub_id, User.role == "tenant_staff")
    )).scalars().all()
    if not staff_ids:
        return
    await db.execute(update(User).where(User.id.in_(staff_ids)).values(status="suspended"))
    await db.execute(update(Employee).where(Employee.user_id.in_(staff_ids)).values(is_active=False))


async def delete_sub_admin(
    *, sub_admin_id: uuid.UUID, admin: User, ip_address: str | None, db: AsyncSession,
) -> dict:
    """Retire a tenant: release their clients, then deactivate the account.

    Soft, not a row delete — the same shape as employee_service.delete_employee,
    and for the same reason: `audit_logs.admin_id` is a foreign key to `users`,
    so hard-deleting anyone who has ever performed an audited action raises a
    ForeignKeyViolation. Destroying the row would also destroy the record of what
    that tenant did, which is the one thing an audit trail must not lose.

    Clients are never deleted — they are real traders with balances — and they
    are released first so no row is left pointing at a retired tenant.
    """
    _only_super_admin(admin)
    sub = await _load_sub_admin(sub_admin_id, db)

    await _retire_tenant_staff(sub.id, db)
    released = (await db.execute(
        update(User)
        .where(User.assigned_admin_id == sub.id, User.role != "tenant_staff")
        .values(assigned_admin_id=None,
                last_transferred_at=datetime.now(timezone.utc),
                last_transferred_by=admin.id)
        .returning(User.id)
    )).scalars().all()

    emp = await _employee_row(sub.id, db)
    if emp is not None:
        emp.is_active = False
    # 'suspended' rather than 'blocked': both stop the login, but suspended is
    # what delete_employee uses for a retired account and reads as final.
    sub.status = "suspended"
    # A retired broker must stop owning a domain: otherwise it keeps serving
    # their brand and attributing new signups to a tenant nobody can manage.
    old_domain = sub.custom_domain
    sub.custom_domain = None
    sub.custom_domain_status = None
    sub.custom_domain_last_error = None
    sub.app_subdomain = None
    sub.admin_subdomain = None

    await write_audit_log(
        db, admin.id, "delete_sub_admin", "sub_admin", sub_admin_id,
        old_values={"email": sub.email, "status": "active", "custom_domain": old_domain},
        new_values={"status": "suspended", "clients_released": len(released)},
        ip_address=ip_address,
    )
    await db.commit()
    from packages.common.src import tenant_hosts
    from packages.common.src.redis_client import bump_tenant_quotes_version
    tenant_hosts.invalidate()
    await bump_tenant_quotes_version()
    return {"message": "Sub-admin deactivated", "clients_released": len(released)}


# Rows that are a user's own and go with them. Every other reference to their
# user id (approved_by, reviewed_by, audit admin_id, ...) is nulled, so the
# history row survives without the name.
_OWN_ROW_TABLES = {"employees", "notifications", "charge_configs", "spread_configs", "swap_configs"}

# Tables whose rows belong to one sub-broker through `owner_admin_id`, in an
# order that deletes referencing rows before the rows they reference
# (contests and configs point at account groups). Any other table with an
# owner_admin_id column is found in the catalog and deleted after these.
_OWNED_TABLE_ORDER = (
    "contests", "bonus_offers", "ib_commission_plans", "banners", "bank_accounts",
    "admin_deposit_wallets", "charge_configs", "spread_configs", "swap_configs",
    "account_groups", "tenant_settings",
)

_FK_TO = """
    SELECT cl.relname AS tbl, att.attname AS col, att.attnotnull AS notnull,
           con.confdeltype::text AS ondel
      FROM pg_constraint con
      JOIN pg_class cl ON cl.oid = con.conrelid
      JOIN pg_namespace ns ON ns.oid = cl.relnamespace AND ns.nspname = 'public'
      JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = con.conkey[1]
     WHERE con.contype = 'f'
       AND con.confrelid = CAST(:target AS regclass)
       AND array_length(con.conkey, 1) = 1
"""


async def _delete_user_row(user_id: uuid.UUID, db: AsyncSession) -> None:
    """Delete one user row: their own rows go, every other reference is
    nulled. Raises 409 if a NOT NULL reference (real history) still holds it."""
    from sqlalchemy import text

    refs = (await db.execute(text(_FK_TO), {"target": "public.users"})).all()
    for tbl, col, notnull, ondel in refs:
        if ondel not in ("a", "r"):
            continue  # CASCADE / SET NULL: the database does it
        params = {"id": user_id}
        if tbl in _OWN_ROW_TABLES:
            await db.execute(text(f'DELETE FROM "{tbl}" WHERE "{col}" = :id'), params)
        elif not notnull:
            await db.execute(text(f'UPDATE "{tbl}" SET "{col}" = NULL WHERE "{col}" = :id'), params)
        else:
            n = (await db.execute(text(f'SELECT count(*) FROM "{tbl}" WHERE "{col}" = :id'), params)).scalar()
            if n:
                raise HTTPException(
                    status_code=409,
                    detail=f"Cannot delete: this broker still has records in {tbl}. Deactivate instead.",
                )
    await db.execute(text('DELETE FROM users WHERE id = :id'), {"id": user_id})


async def _purge_tenant_data(sub_id: uuid.UUID, db: AsyncSession) -> dict:
    """Delete everything the sub-broker owns (owner_admin_id rows), keeping
    their former clients' accounts and history intact.

    Nulling owner_admin_id instead, which is what a plain user delete did,
    is the worst outcome: NULL owner means PLATFORM, so the deleted broker's
    account types, bank accounts, deposit wallets, bonuses, banners and
    contests became the platform's own and were offered to every client.

    Returns what was removed, and the banner image names to delete from disk
    after the commit.
    """
    from sqlalchemy import text

    owned = [t for (t,) in (await db.execute(text(
        "SELECT table_name FROM information_schema.columns "
        "WHERE table_schema = 'public' AND column_name = 'owner_admin_id'"
    ))).all()]
    order = [t for t in _OWNED_TABLE_ORDER if t in owned] + sorted(t for t in owned if t not in _OWNED_TABLE_ORDER)
    p = {"sub": sub_id}

    # Former clients' trading accounts in the broker's account types move to
    # the platform's matching type (same demo/live, same name if there is
    # one), so they keep trading on platform terms. (TuskaEx has no cent
    # accounts, so there is no currency to match on.)
    groups = (await db.execute(text(
        "SELECT id, name, is_demo FROM account_groups WHERE owner_admin_id = :sub"), p)).all()
    for gid, name, demo in groups:
        target = (await db.execute(text("""
            SELECT id FROM account_groups
             WHERE owner_admin_id IS NULL AND is_demo = :demo
             ORDER BY (lower(name) = lower(:name)) DESC, is_active DESC, created_at
             LIMIT 1"""), {"demo": bool(demo), "name": name or ""})).scalar()
        await db.execute(text("UPDATE trading_accounts SET account_group_id = :t WHERE account_group_id = :g"),
                         {"t": target, "g": gid})

    # Accounts that only existed for the broker's contests end with them.
    if "contests" in owned:
        await db.execute(text("""
            UPDATE trading_accounts SET is_active = FALSE
             WHERE contest_id IN (SELECT id FROM contests WHERE owner_admin_id = :sub)"""), p)

    banners: list[str] = []
    if "banners" in owned:
        banners = [u for (u,) in (await db.execute(text(
            "SELECT image_url FROM banners WHERE owner_admin_id = :sub"), p)).all() if u]

    counts: dict[str, int] = {}
    for tbl in order:
        # Rows elsewhere pointing at the rows about to go: history keeps its
        # row and loses the link (a deposit keeps its amount, not the bank).
        for dep, col, notnull, ondel in (await db.execute(text(_FK_TO), {"target": f"public.{tbl}"})).all():
            if dep in owned or ondel not in ("a", "r") or notnull:
                continue
            await db.execute(text(
                f'UPDATE "{dep}" SET "{col}" = NULL WHERE "{col}" IN '
                f'(SELECT id FROM "{tbl}" WHERE owner_admin_id = :sub)'), p)
        n = (await db.execute(text(f'DELETE FROM "{tbl}" WHERE owner_admin_id = :sub'), p)).rowcount
        if n:
            counts[tbl] = n

    # The broker's own audit trail (entries scoped to their tenant).
    n = (await db.execute(text("DELETE FROM audit_logs WHERE tenant_id = :sub"), p)).rowcount
    if n:
        counts["audit_logs"] = n
    return {"counts": counts, "banners": banners}


def _remove_files(logo: str | None, banners: list[str]) -> None:
    """Best effort: a stale file is harmless, a failed delete must not 500."""
    from pathlib import Path
    try:
        if logo:
            from services.branding_service import UPLOAD_DIR as logo_dir
            (logo_dir / Path(logo).name).unlink(missing_ok=True)
        if banners:
            from services.banner_service import UPLOAD_DIR as banner_dir
            for url in banners:
                (banner_dir / Path(url).name).unlink(missing_ok=True)
    except Exception as e:  # noqa: BLE001
        logger.warning("Could not remove a deleted broker's files: %s", e)


async def hard_delete_sub_admin(
    *, sub_admin_id: uuid.UUID, admin: User, ip_address: str | None, db: AsyncSession,
) -> dict:
    """Remove a broker completely: login, staff, domain, website, branding,
    logo, account types, spreads, swaps, charges, bank accounts, deposit
    wallets, bonuses, IB plans, banners, contests, settings and their audit
    trail.

    Their clients are real traders with balances, so they are never deleted:
    they move to the platform pool, and their accounts to the platform's
    matching account type, with all trade and money history kept.
    """
    _only_super_admin(admin)
    sub = await _load_sub_admin(sub_admin_id, db)
    email, domain, logo = sub.email, sub.custom_domain, sub.logo_url

    released = (await db.execute(
        update(User)
        .where(User.assigned_admin_id == sub.id, User.role != "tenant_staff")
        .values(assigned_admin_id=None,
                last_transferred_at=datetime.now(timezone.utc),
                last_transferred_by=admin.id)
        .returning(User.id)
    )).scalars().all()

    try:
        purged = await _purge_tenant_data(sub.id, db)
        # The broker's own staff go with them (not released as clients).
        staff_ids = (await db.execute(
            select(User.id).where(User.assigned_admin_id == sub.id, User.role == "tenant_staff")
        )).scalars().all()
        for sid in staff_ids:
            await _delete_user_row(sid, db)
        await _delete_user_row(sub.id, db)
    except HTTPException:
        await db.rollback()
        raise

    await write_audit_log(
        db, admin.id, "hard_delete_sub_admin", "sub_admin", sub_admin_id,
        old_values={"email": email, "custom_domain": domain},
        new_values={"deleted": True, "clients_released": len(released),
                    "staff_deleted": len(staff_ids), "removed": purged["counts"]},
        ip_address=ip_address,
    )
    await db.commit()
    _remove_files(logo, purged["banners"])
    from packages.common.src import tenant_hosts
    from packages.common.src.redis_client import bump_tenant_quotes_version
    tenant_hosts.invalidate()
    await bump_tenant_quotes_version()
    return {"message": "Sub-broker deleted", "clients_released": len(released),
            "staff_deleted": len(staff_ids), "removed": purged["counts"]}


# ─── Tenant branding, set by the platform owner ──────────────────────────
#
# branding_service's own routes act on the caller's row. These act on a
# tenant's, which is the only way a brand gets configured now that tenants no
# longer self-serve. The write functions take the actor for authorisation and
# the owner for the mutation; see branding_service.update_branding.


async def _brand_target(sub_admin_id: uuid.UUID, admin: User, db: AsyncSession) -> User:
    """The tenant row to write, after checking the caller may write it."""
    from services import branding_service as _b

    _only_super_admin(admin)
    _b.assert_enabled()
    return _b.load_brand_owner_sync(await _load_sub_admin(sub_admin_id, db))


async def get_branding(*, sub_admin_id: uuid.UUID, admin: User, db: AsyncSession) -> dict:
    from services import branding_service as _b

    sub = await _brand_target(sub_admin_id, admin, db)
    out = _b.to_profile(sub)
    code = await _b.ensure_public_code(sub, db)
    out["public_code"] = code
    out["referral_link"] = _b.referral_link(code)
    out["domain"] = _b.domain_payload(sub)
    return out


async def update_branding(
    *, sub_admin_id: uuid.UUID, brand_name: str | None, support_email: str | None,
    support_whatsapp: str | None, admin: User, ip_address: str | None,
    db: AsyncSession, brand_color: str | None = None, admin_color: str | None = None,
    website_enabled: bool | None = None, company_legal_name: str | None = None,
    company_address: str | None = None, website_headline: str | None = None,
    website_subheadline: str | None = None, website_about: str | None = None,
    website_template: str | None = None, website_reshuffle: bool | None = None,
) -> dict:
    from services import branding_service as _b

    sub = await _brand_target(sub_admin_id, admin, db)
    old = {"brand_name": sub.brand_name, "support_email": sub.support_email,
           "support_whatsapp": sub.support_whatsapp,
           "brand_color": sub.brand_color, "admin_color": sub.admin_color,
           "website_enabled": bool(sub.website_enabled)}
    out = await _b.update_branding(
        admin=admin, owner=sub, brand_name=brand_name,
        support_email=support_email, support_whatsapp=support_whatsapp,
        brand_color=brand_color, admin_color=admin_color,
        website_enabled=website_enabled, company_legal_name=company_legal_name,
        company_address=company_address, website_headline=website_headline,
        website_subheadline=website_subheadline, website_about=website_about,
        website_template=website_template, website_reshuffle=website_reshuffle, db=db,
    )
    await write_audit_log(
        db, admin.id, "update_sub_admin_branding", "sub_admin", sub.id,
        old_values=old,
        new_values={"brand_name": out["brand_name"],
                    "support_email": out["support_email"],
                    "support_whatsapp": out["support_whatsapp"],
                    "brand_color": out["brand_color"],
                    "admin_color": out["admin_color"],
                    "website_enabled": out["website_enabled"]},
        ip_address=ip_address,
    )
    await db.commit()
    return out


async def upload_logo(
    *, sub_admin_id: uuid.UUID, file, admin: User, ip_address: str | None,
    db: AsyncSession,
) -> dict:
    from services import branding_service as _b

    sub = await _brand_target(sub_admin_id, admin, db)
    out = await _b.upload_logo(admin=admin, owner=sub, file=file, db=db)
    await write_audit_log(
        db, admin.id, "update_sub_admin_branding_logo", "sub_admin", sub.id,
        new_values={"logo_url": out["logo_url"]}, ip_address=ip_address,
    )
    await db.commit()
    return out


async def clear_logo(
    *, sub_admin_id: uuid.UUID, admin: User, ip_address: str | None, db: AsyncSession,
) -> dict:
    """Remove a broker's logo; their domain then shows the platform fallback."""
    from services import branding_service as _b

    sub = await _brand_target(sub_admin_id, admin, db)
    previous = sub.logo_url
    out = await _b.clear_logo(admin=admin, owner=sub, db=db)
    await write_audit_log(
        db, admin.id, "clear_sub_admin_branding_logo", "sub_admin", sub.id,
        old_values={"logo_url": previous}, ip_address=ip_address,
    )
    await db.commit()
    return out


async def disconnect_domain(
    *, sub_admin_id: uuid.UUID, admin: User, ip_address: str | None, db: AsyncSession,
) -> dict:
    """Detach a broker's custom domain; it stops resolving to them at once."""
    from services import branding_service as _b
    from packages.common.src import tenant_hosts

    _only_super_admin(admin)
    sub = await _load_sub_admin(sub_admin_id, db)
    old = {"custom_domain": sub.custom_domain, "custom_domain_status": sub.custom_domain_status}
    sub.custom_domain = None
    sub.app_subdomain = None
    sub.admin_subdomain = None
    sub.custom_domain_status = None
    sub.custom_domain_last_error = None
    sub.custom_domain_provisioned_at = None
    await write_audit_log(
        db, admin.id, "disconnect_sub_admin_domain", "sub_admin", sub.id,
        old_values=old, new_values={"custom_domain": None}, ip_address=ip_address,
    )
    await db.commit()
    tenant_hosts.invalidate()
    return _b.domain_payload(sub)


async def update_smtp(
    *, sub_admin_id: uuid.UUID, host: str | None, port: int | None,
    user: str | None, password: str | None, sender: str | None, tls: bool | None,
    admin: User, ip_address: str | None, db: AsyncSession,
) -> dict:
    from services import branding_service as _b

    sub = await _brand_target(sub_admin_id, admin, db)
    out = await _b.update_smtp(
        admin=admin, owner=sub, host=host, port=port, user=user,
        password=password, sender=sender, tls=tls, db=db,
    )
    # The password is deliberately absent from both sides of the log — it is a
    # credential the tenant supplied, and an audit row is not the place for it.
    await write_audit_log(
        db, admin.id, "update_sub_admin_smtp", "sub_admin", sub.id,
        new_values={"smtp_host": out["smtp_host"], "smtp_from": out["smtp_from"],
                    "smtp_user": out["smtp_user"], "smtp_port": out["smtp_port"]},
        ip_address=ip_address,
    )
    await db.commit()
    return out


# ─── Pool assignment ─────────────────────────────────────────────────────

async def assign_users(
    *, user_ids: list[uuid.UUID], sub_admin_id: uuid.UUID | None,
    admin: User, ip_address: str | None, db: AsyncSession,
) -> dict:
    """Move clients into a tenant's pool, or back to the platform when
    sub_admin_id is None. Used by both the single and bulk endpoints."""
    _only_super_admin(admin)
    if sub_admin_id is not None:
        await _load_sub_admin(sub_admin_id, db)

    moved, failed = [], []
    for uid in user_ids:
        row = (await db.execute(select(User).where(User.id == uid))).scalar_one_or_none()
        if row is None:
            failed.append({"user_id": str(uid), "reason": "not found"})
            continue
        # Only clients get pooled. Assigning staff would put a sub-admin inside
        # another sub-admin's scope check.
        if row.role != "user":
            failed.append({"user_id": str(uid), "reason": "not a client account"})
            continue
        row.assigned_admin_id = sub_admin_id
        row.last_transferred_at = datetime.now(timezone.utc)
        row.last_transferred_by = admin.id
        moved.append(str(uid))

    await write_audit_log(
        db, admin.id, "reassign_users", "sub_admin", sub_admin_id,
        new_values={"moved": moved, "failed": failed,
                    "to": str(sub_admin_id) if sub_admin_id else "platform"},
        ip_address=ip_address,
    )
    await db.commit()
    from packages.common.src.redis_client import bump_tenant_quotes_version
    await bump_tenant_quotes_version()  # moved clients' quotes follow at once
    return {"moved": len(moved), "failed": failed}


# ─── Impersonation ───────────────────────────────────────────────────────

async def impersonate(
    *, sub_admin_id: uuid.UUID, admin: User, ip_address: str | None, db: AsyncSession,
) -> dict:
    """Mint an admin token for the sub-admin, mirroring login_as_employee."""
    _only_super_admin(admin)
    sub = await _load_sub_admin(sub_admin_id, db)

    import jwt
    from packages.common.src.config import get_settings
    settings = get_settings()

    expire = datetime.utcnow() + timedelta(hours=8)
    token = jwt.encode(
        {
            "admin_id": str(sub.id),
            "role": sub.role,
            "type": "admin",
            "employee_role": SUB_ADMIN_ROLE,
            "impersonated_by": str(admin.id),
            "exp": expire,
            "iat": datetime.utcnow(),
        },
        settings.ADMIN_JWT_SECRET,
        algorithm=settings.ADMIN_JWT_ALGORITHM,
    )

    await write_audit_log(
        db, admin.id, "impersonate_sub_admin", "sub_admin", sub.id,
        new_values={"email": sub.email}, ip_address=ip_address,
    )
    await db.commit()
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": 8 * 3600,
        "sub_admin": {"id": str(sub.id), "email": sub.email,
                      "full_name": _full_name(sub)},
    }

async def assign_domain(
    *, sub_admin_id: uuid.UUID, domain: str, app_subdomain: str | None,
    admin_subdomain: str | None, admin: User, ip_address: str | None,
    db: AsyncSession,
) -> dict:
    """Point a white-label domain at a sub-admin, from the super-admin's side.

    Until this existed the only way to attach a domain was `PUT/POST
    /admin/branding/domain`, which acts on `admin.id` — the caller's OWN row. So
    a super-admin could not put a domain on a tenant: they had to hand the
    tenant their own login and have them do it, and a domain the super-admin had
    already claimed had to be disconnected from that account first.

    That mattered more than it looks. A domain sitting on the super-admin's row
    resolves, via tenant_resolver._pool_id, to the PLATFORM pool — super_admin
    is what NULL assigned_admin_id means — so every signup on it landed in
    TuskaEx and the tenant's own Users page stayed empty while their branding
    rendered perfectly. Indistinguishable from a broken feature.

    Moves rather than copies: `custom_domain` is uniquely indexed, so whoever
    holds it now (super-admin included) is cleared in the same transaction.

    Status goes straight to READY. The operator is asserting that nginx already
    serves these hostnames — which is true whenever the domain is being moved
    off a row where it was already live. `verify_domain` cannot confirm it
    anyway: tenant hosts are proxied through Cloudflare, so their A records
    resolve to Cloudflare and never to PLATFORM_PUBLIC_IP.
    """
    from services import branding_service as _b

    _only_super_admin(admin)
    sub = await _load_sub_admin(sub_admin_id, db)

    d = _b.normalise_domain(domain)
    app_label = _b.normalise_label(app_subdomain) if app_subdomain else None
    admin_label = (
        _b.normalise_label(admin_subdomain, for_admin_panel=True)
        if admin_subdomain else None
    )
    if app_label and admin_label and app_label == admin_label:
        raise HTTPException(
            status_code=400, detail="The app and admin hosts must differ."
        )

    previous = (
        await db.execute(
            select(User).where(User.custom_domain == d, User.id != sub.id)
        )
    ).scalars().all()
    for row in previous:
        row.custom_domain = None
        row.app_subdomain = None
        row.admin_subdomain = None
        row.custom_domain_status = None
        row.custom_domain_last_error = None
        row.custom_domain_provisioned_at = None

    # Land the clears BEFORE the row below claims the domain.
    #
    # `custom_domain` carries a plain unique index, checked per row and not
    # deferred to commit. Both writes sat in one unit of work, and SQLAlchemy
    # orders a flush by mapper and primary key rather than by dependency — it
    # even folds same-table updates into a single executemany. So whenever the
    # new holder happened to be written first, Postgres saw two rows claiming
    # the domain and raised ux_users_custom_domain, which surfaced as a bare
    # "Internal server error" on the Assign button.
    #
    # Reassigning a domain is the normal case here — the form says outright
    # that the current holder will lose it — so this is the path that has to
    # work, not an edge case. One extra round trip inside the same transaction;
    # nothing is committed yet, and a later failure still rolls the clears back.
    if previous:
        await db.flush()

    old = {
        "custom_domain": sub.custom_domain,
        "custom_domain_status": sub.custom_domain_status,
    }
    sub.custom_domain = d
    sub.app_subdomain = app_label
    sub.admin_subdomain = admin_label
    sub.custom_domain_status = _b.STATUS_READY
    sub.custom_domain_last_error = None
    sub.custom_domain_provisioned_at = datetime.now(timezone.utc)

    await write_audit_log(
        db, admin.id, "assign_sub_admin_domain", "sub_admin", sub.id,
        old_values=old,
        new_values={
            "custom_domain": d,
            "app_subdomain": app_label,
            "admin_subdomain": admin_label,
            "custom_domain_status": _b.STATUS_READY,
            "taken_from": [r.email for r in previous] or None,
        },
        ip_address=ip_address,
    )
    await db.commit()

    # CORS + cookie scope read a 60-second snapshot of READY domains; without
    # this the tenant's own host is refused for up to a minute after the move.
    _b._tenant_hosts.invalidate()
    return await _to_dto(sub, db)
