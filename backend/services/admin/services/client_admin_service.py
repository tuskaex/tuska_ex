"""Admin client management.

- Create a client (user + first trading account) and add more trading accounts.
- Reset a client's login password or an account's master / investor (trading)
  password. Passwords are stored only as bcrypt hashes; the new password is
  returned ONCE so the admin can hand it to the client, and is never readable
  again (the same rule as MetaTrader managers).
- Move a trading account to another account type (group).
- List the accounts that belong to an account type.
- List the clients who are online now, with IP and device.
"""
import json
import secrets
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, select, update, func
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.auth import hash_password, verify_password
from packages.common.src.password_policy import validate_password_strength
from packages.common.src.models import (
    User, TradingAccount, AccountGroup, AlgoApiKey, UserRefreshToken, UserSession,
    PasswordResetToken,
)
from dependencies import write_audit_log, scope_user_ids
from packages.common.src.account_groups import groups_criterion
from packages.common.src.tenant_scope import admin_owner_id, client_owner_id, owned_by

# Labels of the desktop sessions an account password opens (gateway
# account_service uses the same strings); changing the password revokes them.
ACCOUNT_LOGIN_LABEL_MASTER = "Account login (master)"
ACCOUNT_LOGIN_LABEL_INVESTOR = "Account login (investor)"
DEMO_START_BALANCE = Decimal("10000")


# ─── Request bodies ────────────────────────────────────────────────────────

class CreateClientRequest(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(default="", max_length=100)
    email: str = Field(min_length=3, max_length=255)
    phone: Optional[str] = Field(default=None, max_length=30)
    country: Optional[str] = Field(default=None, max_length=100)
    password: Optional[str] = Field(default=None, max_length=128)  # empty = generate
    account_group_id: uuid.UUID
    leverage: Optional[int] = None
    is_demo: bool = False


class AddAccountRequest(BaseModel):
    account_group_id: uuid.UUID
    leverage: Optional[int] = None
    is_demo: bool = False


class ResetPasswordRequest(BaseModel):
    target: str = Field(pattern="^(login|master|investor)$")
    account_id: Optional[uuid.UUID] = None   # required for master / investor
    password: Optional[str] = Field(default=None, max_length=128)  # empty = generate


class ChangeGroupRequest(BaseModel):
    account_group_id: uuid.UUID


# ─── Helpers ───────────────────────────────────────────────────────────────

def generate_password(length: int = 10) -> str:
    """Same rules as the gateway's account passwords: lower, upper, digit and
    symbol all present, no look-alike characters (the admin reads it out)."""
    lower, upper, digits, symbol = "abcdefghijkmnpqrstuvwxyz", "ABCDEFGHJKLMNPQRSTUVWXYZ", "23456789", "!@#$%&*?"
    every = lower + upper + digits + symbol
    chars = [secrets.choice(lower), secrets.choice(upper), secrets.choice(digits), secrets.choice(symbol)]
    chars += [secrets.choice(every) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def _checked_password(pw: Optional[str]) -> tuple[str, bool]:
    """(password, generated?). A typed password must pass the platform policy."""
    pw = (pw or "").strip()
    if not pw:
        return generate_password(), True
    if len(pw) > 128:
        raise HTTPException(status_code=400, detail="Password is too long (max 128).")
    try:
        validate_password_strength(pw)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return pw, False


async def _new_account_number(db: AsyncSession) -> str:
    for _ in range(20):
        num = f"PT{secrets.randbelow(90000000) + 10000000}"
        taken = (await db.execute(
            select(func.count()).select_from(TradingAccount).where(TradingAccount.account_number == num)
        )).scalar()
        if not taken:
            return num
    raise HTTPException(status_code=500, detail="Could not allocate an account number, try again.")


async def _group_for(db: AsyncSession, group_id: uuid.UUID, is_demo: bool, owner_id=None) -> AccountGroup:
    # TuskaEx: account types belong to an owner (NULL = platform, else the
    # sub-broker). Same rule as the client's own Open account page: the
    # broker's types if they have any of this kind, else the platform's.
    group = (await db.execute(select(AccountGroup).where(
        AccountGroup.id == group_id, await groups_criterion(db, owner_id, bool(is_demo))))).scalar_one_or_none()
    if not group or group.is_active is False:
        raise HTTPException(status_code=400, detail="Account type not found or inactive.")
    if bool(group.is_demo) != bool(is_demo):
        raise HTTPException(
            status_code=400,
            detail=f"Account type '{group.name}' is for {'demo' if group.is_demo else 'live'} accounts.",
        )
    return group


def _leverage_cap(group: AccountGroup) -> int:
    caps = [c for c in (group.max_leverage, group.leverage_default) if c]
    return int(min(caps)) if caps else 100


def _pick_leverage(group: AccountGroup, wanted: Optional[int]) -> int:
    cap = _leverage_cap(group)
    if wanted is None:
        return int(min(group.leverage_default or cap, cap))
    if wanted < 1 or wanted > cap:
        raise HTTPException(status_code=400, detail=f"Leverage must be between 1 and {cap} for '{group.name}'.")
    return int(wanted)


async def _open_account(db: AsyncSession, user: User, group: AccountGroup, leverage: Optional[int],
                        is_demo: bool) -> tuple[TradingAccount, str, str]:
    master, investor = generate_password(), generate_password()
    while investor == master:
        investor = generate_password()
    balance = DEMO_START_BALANCE if is_demo else Decimal("0")
    acc = TradingAccount(
        user_id=user.id,
        account_group_id=group.id,
        account_number=await _new_account_number(db),
        balance=balance, equity=balance, free_margin=balance, margin_used=Decimal("0"),
        leverage=_pick_leverage(group, leverage),
        currency="USD",
        is_demo=bool(is_demo),
        is_active=True,
        master_password_hash=hash_password(master),
        investor_password_hash=hash_password(investor),
    )
    db.add(acc)
    await db.flush()
    return acc, master, investor


def _account_event(user_id, acc: TradingAccount, group: AccountGroup) -> None:
    try:
        from packages.common.src.user_emails import send_event
        send_event(
            user_id, "account_opened", account_number=acc.account_number,
            group_name=group.name, leverage=int(acc.leverage or 0),
            currency=acc.currency or "USD", is_demo=bool(acc.is_demo),
            server="TuskaEx-Demo" if acc.is_demo else "TuskaEx-Live",
        )
    except Exception:
        pass


# ─── Create client / add account ───────────────────────────────────────────

async def create_client(body: CreateClientRequest, admin: User, ip_address: str | None, db: AsyncSession) -> dict:
    email = body.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Enter a valid email address.")
    exists = (await db.execute(select(User.id).where(func.lower(User.email) == email))).first()
    if exists:
        raise HTTPException(status_code=409, detail="A user with this email already exists.")
    group = await _group_for(db, body.account_group_id, body.is_demo, admin_owner_id(admin))
    password, generated = _checked_password(body.password)

    now = datetime.now(timezone.utc)
    user = User(
        email=email,
        password_hash=hash_password(password),
        first_name=body.first_name.strip(),
        last_name=(body.last_name or "").strip(),
        phone=(body.phone or "").strip() or None,
        country=(body.country or "").strip() or None,
        role="user",
        status="active",
        kyc_status="pending",
        email_verified=True,          # the admin entered it for the client
        email_verified_at=now,
    )
    # A sub-broker's admin creates clients in their own pool.
    # A sub-broker's (or their staff's) new client joins that broker's pool.
    user.assigned_admin_id = admin_owner_id(admin)
    if hasattr(User, "signup_origin"):
        user.signup_origin = "admin"
    db.add(user)
    await db.flush()

    acc, master, investor = await _open_account(db, user, group, body.leverage, body.is_demo)
    await write_audit_log(
        db, admin.id, "create_client", "user", user.id,
        new_values={"email": email, "account_number": acc.account_number, "account_type": group.name,
                    "leverage": acc.leverage, "is_demo": bool(acc.is_demo), "password_generated": generated},
        ip_address=ip_address,
    )
    await db.commit()
    _account_event(user.id, acc, group)
    return {
        "user_id": str(user.id),
        "email": email,
        "login_password": password,     # shown once
        "password_generated": generated,
        "account_id": str(acc.id),
        "account_number": acc.account_number,
        "account_type": group.name,
        "leverage": acc.leverage,
        "is_demo": bool(acc.is_demo),
        "balance": float(acc.balance or 0),
        "master_password": master,      # shown once
        "investor_password": investor,  # shown once
    }


async def add_trading_account(user_id: uuid.UUID, body: AddAccountRequest, admin: User,
                              ip_address: str | None, db: AsyncSession) -> dict:
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    group = await _group_for(db, body.account_group_id, body.is_demo, await client_owner_id(db, user.id))
    acc, master, investor = await _open_account(db, user, group, body.leverage, body.is_demo)
    await write_audit_log(
        db, admin.id, "add_trading_account", "trading_account", acc.id,
        new_values={"user_id": str(user.id), "account_number": acc.account_number, "account_type": group.name,
                    "leverage": acc.leverage, "is_demo": bool(acc.is_demo)},
        ip_address=ip_address,
    )
    await db.commit()
    _account_event(user.id, acc, group)
    return {
        "account_id": str(acc.id),
        "account_number": acc.account_number,
        "account_type": group.name,
        "leverage": acc.leverage,
        "is_demo": bool(acc.is_demo),
        "balance": float(acc.balance or 0),
        "master_password": master,
        "investor_password": investor,
    }


# ─── Passwords ─────────────────────────────────────────────────────────────

async def reset_password(user_id: uuid.UUID, body: ResetPasswordRequest, admin: User,
                         ip_address: str | None, db: AsyncSession) -> dict:
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    password, generated = _checked_password(body.password)

    if body.target == "login":
        if user.role not in ("user", None) and admin.role != "super_admin":
            raise HTTPException(status_code=403, detail="Only a super admin can reset a staff password.")
        user.password_hash = hash_password(password)
        # Sign the client out everywhere and kill any pending reset codes.
        await db.execute(update(UserRefreshToken).where(
            UserRefreshToken.user_id == user.id, UserRefreshToken.revoked.is_(False)).values(revoked=True))
        await db.execute(update(UserSession).where(
            UserSession.user_id == user.id, UserSession.is_active == True).values(is_active=False))  # noqa: E712
        await db.execute(update(PasswordResetToken).where(
            PasswordResetToken.user_id == user.id, PasswordResetToken.used.is_(False)).values(used=True))
        account_number = None
    else:
        if not body.account_id:
            raise HTTPException(status_code=400, detail="Choose the trading account.")
        acc = (await db.execute(select(TradingAccount).where(
            TradingAccount.id == body.account_id, TradingAccount.user_id == user.id))).scalar_one_or_none()
        if not acc:
            raise HTTPException(status_code=404, detail="Trading account not found")
        other = acc.investor_password_hash if body.target == "master" else acc.master_password_hash
        if other and verify_password(password, other):
            raise HTTPException(status_code=400, detail="Master and investor passwords must be different.")
        if body.target == "master":
            acc.master_password_hash = hash_password(password)
            label = ACCOUNT_LOGIN_LABEL_MASTER
        else:
            acc.investor_password_hash = hash_password(password)
            label = ACCOUNT_LOGIN_LABEL_INVESTOR
        # Desktop sessions opened with the old password stop working.
        await db.execute(update(AlgoApiKey).where(
            AlgoApiKey.account_id == acc.id, AlgoApiKey.is_active == True,  # noqa: E712
            AlgoApiKey.label == label).values(is_active=False))
        account_number = acc.account_number

    await write_audit_log(
        db, admin.id, f"reset_{body.target}_password", "user", user.id,
        new_values={"target": body.target, "account_number": account_number, "password_generated": generated},
        ip_address=ip_address,
    )
    await db.commit()
    if body.target == "login":
        try:
            from packages.common.src.user_emails import send_event, now_utc
            send_event(user.id, "password_changed", when_utc=now_utc(), how="Reset by TuskaEx support")
        except Exception:
            pass
    return {"target": body.target, "account_number": account_number, "password": password,
            "password_generated": generated}


# ─── Account type of one account ───────────────────────────────────────────

async def change_account_group(user_id: uuid.UUID, account_id: uuid.UUID, body: ChangeGroupRequest,
                               admin: User, ip_address: str | None, db: AsyncSession) -> dict:
    acc = (await db.execute(select(TradingAccount).where(
        TradingAccount.id == account_id, TradingAccount.user_id == user_id).with_for_update())).scalar_one_or_none()
    if not acc:
        raise HTTPException(status_code=404, detail="Trading account not found")
    group = await _group_for(db, body.account_group_id, bool(acc.is_demo), await client_owner_id(db, user_id))
    old_group = await db.get(AccountGroup, acc.account_group_id) if acc.account_group_id else None
    if old_group and old_group.id == group.id:
        raise HTTPException(status_code=400, detail=f"The account is already '{group.name}'.")

    old_leverage = int(acc.leverage or 0)
    cap = _leverage_cap(group)
    leverage_note = None
    if old_leverage > cap:
        # Same rule as the client's own leverage change: never re-lever an
        # account under open positions (no surprise margin calls).
        from packages.common.src.models import Position, PositionStatus
        has_open = (await db.execute(
            select(Position.id).where(Position.account_id == acc.id, Position.status == PositionStatus.OPEN).limit(1)
        )).first()
        if has_open:
            raise HTTPException(
                status_code=400,
                detail=f"'{group.name}' allows at most 1:{cap} and this account is at 1:{old_leverage}. "
                       "Close its open positions first, then change the account type.",
            )
        acc.leverage = cap
        leverage_note = f"Leverage lowered from 1:{old_leverage} to 1:{cap} (the maximum of '{group.name}')."
    acc.account_group_id = group.id  # only after every check passed

    await write_audit_log(
        db, admin.id, "change_account_group", "trading_account", acc.id,
        old_values={"account_type": old_group.name if old_group else None, "leverage": old_leverage},
        new_values={"account_type": group.name, "leverage": int(acc.leverage or 0)},
        ip_address=ip_address,
    )
    await db.commit()
    return {"account_id": str(acc.id), "account_number": acc.account_number,
            "old_account_type": old_group.name if old_group else None, "account_type": group.name,
            "leverage": int(acc.leverage or 0), "note": leverage_note}


async def list_group_accounts(group_id: uuid.UUID, db: AsyncSession, admin=None) -> dict:
    owner = admin_owner_id(admin)
    group = (await db.execute(select(AccountGroup).where(
        AccountGroup.id == group_id, owned_by(AccountGroup.owner_admin_id, owner)))).scalar_one_or_none()
    if not group:
        raise HTTPException(status_code=404, detail="Account type not found")
    rows = (await db.execute(
        select(TradingAccount, User)
        .join(User, User.id == TradingAccount.user_id)
        .where(TradingAccount.account_group_id == group_id, owned_by(User.assigned_admin_id, owner))
        .order_by(TradingAccount.created_at.desc())
    )).all()
    items = [{
        "account_id": str(a.id),
        "account_number": a.account_number,
        "user_id": str(u.id),
        "name": " ".join(filter(None, [u.first_name, u.last_name])) or u.email.split("@")[0],
        "email": u.email,
        "balance": float(a.balance or 0),
        "equity": float(a.equity or 0),
        "leverage": a.leverage,
        "is_demo": bool(a.is_demo),
        "is_active": bool(a.is_active),
        "created_at": a.created_at.isoformat() if a.created_at else None,
    } for a, u in rows]
    return {"account_type": group.name, "total": len(items), "items": items}


# ─── Online now ────────────────────────────────────────────────────────────

def _device(ua: str) -> str:
    u = (ua or "").lower()
    if not u:
        return "—"
    if "qt" in u or "tuskaex terminal" in u or "desktop" in u:
        os_ = "Windows" if "windows" in u else ""
        return f"Desktop terminal {os_}".strip()
    os_ = ("Android" if "android" in u else "iPhone" if "iphone" in u else "iPad" if "ipad" in u
           else "Windows" if "windows" in u else "Mac" if "mac os" in u or "macintosh" in u
           else "Linux" if "linux" in u else "")
    br = ("Edge" if "edg/" in u else "Opera" if "opr/" in u else "Chrome" if "chrome/" in u
          else "Firefox" if "firefox/" in u else "Safari" if "safari/" in u else "")
    return " · ".join(x for x in (br, os_) if x) or ua[:40]


async def list_online_users(admin: User | None, db: AsyncSession) -> dict:
    from services.user_service import _redis_db0
    keys: list[str] = []
    async for k in _redis_db0.scan_iter(match="presence:user:*", count=500):
        keys.append(k if isinstance(k, str) else k.decode())
    if not keys:
        return {"total": 0, "items": []}
    vals = await _redis_db0.mget(keys)
    info: dict[uuid.UUID, dict] = {}
    for k, v in zip(keys, vals):
        if not v:
            continue
        try:
            uid = uuid.UUID(k.rsplit(":", 1)[-1])
        except ValueError:
            continue
        try:
            d = json.loads(v) if isinstance(v, str) and v.startswith("{") else {}
        except ValueError:
            d = {}
        info[uid] = d
    if not info:
        return {"total": 0, "items": []}
    q = select(User).where(User.id.in_(list(info)))
    sub = scope_user_ids(admin)
    if sub is not None:
        q = q.where(User.id.in_(sub))
    users = (await db.execute(q)).scalars().all()
    items = []
    for u in users:
        d = info.get(u.id, {})
        items.append({
            "user_id": str(u.id),
            "name": " ".join(filter(None, [u.first_name, u.last_name])) or u.email.split("@")[0],
            "email": u.email,
            "country": u.country,
            "ip": d.get("ip"),
            "device": _device(d.get("ua", "")),
            "source": d.get("src") or "web",
            "account_number": d.get("acct"),
            "last_seen": d.get("ts"),
        })
    items.sort(key=lambda x: x["last_seen"] or "", reverse=True)
    return {"total": len(items), "items": items}


async def list_account_type_options(db: AsyncSession, admin=None) -> dict:
    """Active account types for the New client / Add account / Change type
    pickers. Names and leverage only, so sub-admins can use it too. Exactly the
    types _group_for accepts: a sub-broker without live (or demo) types of
    their own gets the platform's, as their clients do."""
    owner = admin_owner_id(admin)
    rows = (await db.execute(
        select(AccountGroup).where(AccountGroup.is_active.isnot(False), or_(
            and_(AccountGroup.is_demo.isnot(True), await groups_criterion(db, owner, False)),
            and_(AccountGroup.is_demo.is_(True), await groups_criterion(db, owner, True)),
        ))
        .order_by(AccountGroup.is_demo, AccountGroup.name)
    )).scalars().all()
    return {"items": [{
        "id": str(g.id), "name": g.name, "is_demo": bool(g.is_demo),
        "leverage_default": int(g.leverage_default or 100), "max_leverage": _leverage_cap(g),
    } for g in rows]}
