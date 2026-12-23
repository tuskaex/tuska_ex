"""IB Commission distribution — shared by the gateway (market orders, copy
trades) and the b-book engine (pending-order fills) so every filled trade
from a referred user pays the IB chain identically.

When a referred user's trade is filled:
1. Find the referrer IB via the Referral table
2. Pay the IB chain in one of two modes (system setting
   ``ib_commission_mode``, per sub-broker like the MLM split):
   - "percentage" (default): the referring IB's per-lot rate (IB custom
     override > plan) is split up the chain by the plan's mlm_distribution.
   - "difference": every IB has its own per-lot rate. The referring IB gets
     its rate, and each IB above gets its rate minus the highest rate already
     paid below it. Master $10 > Sub $7 > IB $5 pays $5 / $2 / $3.
3. Create IBCommission records and credit each IB where a deposit would
   land: their wallet-bound trading account if they have one, else their
   main wallet

The function only does ``db.add`` + attribute mutations on the passed
session — it never commits. The caller owns the transaction (the gateway
wraps it in a background session it commits; the b-book engine relies on
its monitor loop's commit).
"""
import json
import logging
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import (
    Referral, IBProfile, IBCommission, IBCommissionPlan,
    TradingAccount, Transaction, SystemSetting, Order, User,
)

logger = logging.getLogger("ib-engine")

DEFAULT_MLM_DISTRIBUTION = [40, 25, 15, 10, 10]

COMMISSION_MODES = ("percentage", "difference")
# Upper bound on how far up the chain "difference" mode walks; also guards
# against a parent cycle in bad data.
MAX_CHAIN_DEPTH = 20


def mlm_key(name: str, owner_id: UUID | None) -> str:
    """system_settings key for an MLM setting: the platform's is the bare name,
    a sub-broker's is suffixed with their id."""
    return name if owner_id is None else f"{name}:{owner_id}"


async def default_plan_for(db: AsyncSession, owner_id: UUID | None):
    """The default IB commission plan for an owner: the sub-broker's own
    default, else the platform's."""
    if owner_id is not None:
        plan = (await db.execute(
            select(IBCommissionPlan).where(
                IBCommissionPlan.is_default == True,  # noqa: E712
                IBCommissionPlan.owner_admin_id == owner_id,
            ).limit(1)
        )).scalar_one_or_none()
        if plan:
            return plan
    return (await db.execute(
        select(IBCommissionPlan).where(
            IBCommissionPlan.is_default == True,  # noqa: E712
            IBCommissionPlan.owner_admin_id.is_(None),
        ).limit(1)
    )).scalar_one_or_none()


async def get_mlm_distribution(db: AsyncSession, owner_id: UUID | None = None) -> list[int]:
    setting = None
    if owner_id is not None:
        setting = (await db.execute(
            select(SystemSetting).where(SystemSetting.key == mlm_key("mlm_distribution", owner_id))
        )).scalar_one_or_none()
    if setting is None:
        result = await db.execute(
            select(SystemSetting).where(SystemSetting.key == "mlm_distribution")
        )
        setting = result.scalar_one_or_none()
    if setting and setting.value:
        val = setting.value
        if isinstance(val, str):
            try:
                val = json.loads(val)
            except Exception:
                return DEFAULT_MLM_DISTRIBUTION
        if isinstance(val, list):
            return [int(x) for x in val]
    return DEFAULT_MLM_DISTRIBUTION


async def get_commission_mode(db: AsyncSession, owner_id: UUID | None = None) -> str:
    """"percentage" or "difference" for an owner (sub-broker), else the
    platform's setting, else "percentage"."""
    setting = None
    if owner_id is not None:
        setting = (await db.execute(
            select(SystemSetting).where(SystemSetting.key == mlm_key("ib_commission_mode", owner_id))
        )).scalar_one_or_none()
    if setting is None:
        setting = (await db.execute(
            select(SystemSetting).where(SystemSetting.key == "ib_commission_mode")
        )).scalar_one_or_none()
    val = setting.value if setting else None
    if isinstance(val, str):
        val = val.strip().strip('"')
    return val if val in COMMISSION_MODES else "percentage"


async def get_self_commission(db: AsyncSession, owner_id: UUID | None = None) -> bool:
    """Whether an IB earns commission on its OWN trades (system setting
    ``ib_self_commission``, per sub-broker like the commission mode). Off
    unless an admin switches it on in MLM Config."""
    setting = None
    if owner_id is not None:
        setting = (await db.execute(
            select(SystemSetting).where(SystemSetting.key == mlm_key("ib_self_commission", owner_id))
        )).scalar_one_or_none()
    if setting is None:
        setting = (await db.execute(
            select(SystemSetting).where(SystemSetting.key == "ib_self_commission")
        )).scalar_one_or_none()
    val = setting.value if setting else None
    if isinstance(val, str):
        val = val.strip().strip('"').lower() in ("1", "true", "yes", "on")
    return bool(val)


async def ib_rate_per_lot(db: AsyncSession, ib: IBProfile) -> Decimal:
    """An IB's own per-lot rate in USD: custom override > assigned plan > the
    owner's default plan. 0 when none is set."""
    if ib.custom_commission_per_lot is not None and ib.custom_commission_per_lot > 0:
        return Decimal(str(ib.custom_commission_per_lot))
    plan = None
    if ib.commission_plan_id:
        plan = await db.get(IBCommissionPlan, ib.commission_plan_id)
    if plan is None:
        from .tenant_scope import client_owner_id
        plan = await default_plan_for(db, await client_owner_id(db, ib.user_id))
    if plan is not None and plan.commission_per_lot is not None and plan.commission_per_lot > 0:
        return Decimal(str(plan.commission_per_lot))
    return Decimal("0")


async def rate_chain_error(db: AsyncSession, ib: IBProfile, new_rate: Decimal) -> str | None:
    """In "difference" mode an IB's rate must not exceed its parent's (the
    parent's share is the gap) and must not be below any direct sub-IB's.
    Returns a message when ``new_rate`` breaks that, else None."""
    if ib.parent_ib_id:
        parent = await db.get(IBProfile, ib.parent_ib_id)
        if parent is not None and parent.is_active:
            parent_rate = await ib_rate_per_lot(db, parent)
            if new_rate > parent_rate:
                return (f"Rate ${new_rate:.2f}/lot is above the parent IB's rate "
                        f"(${parent_rate:.2f}/lot). Set it at or below the parent's rate.")
    children = (await db.execute(
        select(IBProfile).where(IBProfile.parent_ib_id == ib.id, IBProfile.is_active == True)  # noqa: E712
    )).scalars().all()
    for child in children:
        child_rate = await ib_rate_per_lot(db, child)
        if child_rate > new_rate:
            return (f"Rate ${new_rate:.2f}/lot is below a sub-IB's rate "
                    f"(${child_rate:.2f}/lot). Lower the sub-IB first.")
    return None


async def distribute_ib_commission(
    db: AsyncSession,
    trader_user_id: UUID,
    order_id: UUID,
    lots: Decimal,
    instrument_symbol: str,
):
    """Called after an order is filled. Distributes commission to the IB chain.

    Runs in a savepoint: a failure rolls back only the commission, never the
    caller's fill that shares this session."""
    async with db.begin_nested():
        await _distribute(db, trader_user_id, order_id, lots, instrument_symbol)


async def _distribute(
    db: AsyncSession,
    trader_user_id: UUID,
    order_id: UUID,
    lots: Decimal,
    instrument_symbol: str,
):
    from .tenant_scope import client_owner_id

    # Self-trade commission: when switched on, an active IB's own trade pays
    # the chain exactly as if the IB were its own client — the IB is level 1
    # at its own rate and the IBs above it are paid as usual. Off, the IB's own
    # trades pay whoever referred the IB (or nobody), as before.
    direct_ib = None
    own_ib = (await db.execute(
        select(IBProfile.id, IBProfile.user_id).where(
            IBProfile.user_id == trader_user_id, IBProfile.is_active == True,  # noqa: E712
        )
    )).first()
    if own_ib is not None and await get_self_commission(db, await client_owner_id(db, own_ib.user_id)):
        direct_ib = (await db.execute(
            select(IBProfile).where(IBProfile.id == own_ib.id, IBProfile.is_active == True)  # noqa: E712
            .with_for_update().execution_options(populate_existing=True)
        )).scalar_one_or_none()

    if direct_ib is None:
        referral_q = await db.execute(
            select(Referral).where(Referral.referred_id == trader_user_id)
        )
        # A user could (defensively) have more than one referral row; take the
        # earliest attribution rather than letting scalar_one_or_none() raise and
        # silently swallow the whole distribution.
        referral = referral_q.scalars().first()
        if not referral or not referral.ib_profile_id:
            return

        ib_profile_q = await db.execute(
            select(IBProfile).where(IBProfile.id == referral.ib_profile_id, IBProfile.is_active == True)
            # Locked: concurrent fills each add to total_earned. The chain is always
            # walked child -> parent, so the lock order can't deadlock.
            .with_for_update().execution_options(populate_existing=True)
        )
        direct_ib = ib_profile_q.scalar_one_or_none()
        if not direct_ib:
            return

    # The per-lot rate is USD per standard lot.
    trader_acct = (await db.execute(
        select(TradingAccount.is_demo)
        .join(Order, Order.account_id == TradingAccount.id)
        .where(Order.id == order_id)
    )).first()
    # Demo trades are play money; they never pay real commission.
    if trader_acct is not None and trader_acct.is_demo:
        return
    std_lots = lots

    # The IB's owner (sub-broker or platform) decides the default plan, the
    # MLM split and the commission mode.
    ib_owner = await client_owner_id(db, direct_ib.user_id)

    if await get_commission_mode(db, ib_owner) == "difference":
        await _distribute_difference(
            db, direct_ib, trader_user_id, order_id, lots, std_lots, instrument_symbol,
        )
        return

    plan = None
    if direct_ib.commission_plan_id:
        plan_q = await db.execute(
            select(IBCommissionPlan).where(IBCommissionPlan.id == direct_ib.commission_plan_id)
        )
        plan = plan_q.scalar_one_or_none()
    if not plan:
        plan = await default_plan_for(db, ib_owner)

    # Effective per-lot rate: direct IB's custom override beats plan; plan beats nothing.
    per_lot = None
    if direct_ib.custom_commission_per_lot is not None and direct_ib.custom_commission_per_lot > 0:
        per_lot = Decimal(str(direct_ib.custom_commission_per_lot))
    elif plan and plan.commission_per_lot is not None:
        per_lot = Decimal(str(plan.commission_per_lot))

    if per_lot is None or per_lot <= 0:
        logger.warning(
            "IB commission skipped: no per-lot rate for IB %s (set a custom rate or a default plan)",
            direct_ib.referral_code,
        )
        return

    total_commission = per_lot * std_lots
    if total_commission <= 0:
        return

    # Prefer plan's MLM distribution; fall back to global SystemSetting; then default.
    mlm_dist: list[int] | None = None
    if plan and plan.mlm_distribution:
        raw = plan.mlm_distribution
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except Exception:
                raw = None
        if isinstance(raw, list) and raw:
            mlm_dist = [int(x) for x in raw]
    if mlm_dist is None:
        mlm_dist = await get_mlm_distribution(db, ib_owner)

    current_ib = direct_ib
    for level, pct in enumerate(mlm_dist, start=1):
        if current_ib is None:
            break

        share = total_commission * Decimal(str(pct)) / Decimal("100")
        if share > 0:
            await _pay_ib(db, current_ib, share, level, trader_user_id, order_id, lots, instrument_symbol)
        current_ib = await _get_parent_ib(current_ib, db)


async def _distribute_difference(
    db: AsyncSession,
    direct_ib: IBProfile,
    trader_user_id: UUID,
    order_id: UUID,
    lots: Decimal,
    std_lots: Decimal,
    instrument_symbol: str,
):
    """Rate-difference payout: each IB earns its own rate minus the highest
    rate already paid below it, so the chain in total pays the top rate."""
    if std_lots <= 0:
        return
    paid_rate = Decimal("0")
    current_ib = direct_ib
    seen: set = set()
    level = 1
    while current_ib is not None and level <= MAX_CHAIN_DEPTH and current_ib.id not in seen:
        seen.add(current_ib.id)
        rate = await ib_rate_per_lot(db, current_ib)
        gap = rate - paid_rate
        if gap > 0:
            await _pay_ib(db, current_ib, gap * std_lots, level, trader_user_id, order_id, lots, instrument_symbol)
            paid_rate = rate
        current_ib = await _get_parent_ib(current_ib, db)
        level += 1
    if paid_rate <= 0:
        logger.warning(
            "IB commission skipped: no per-lot rate in the chain of IB %s", direct_ib.referral_code,
        )


async def _pay_ib(
    db: AsyncSession,
    ib: IBProfile,
    share: Decimal,
    level: int,
    trader_user_id: UUID,
    order_id: UUID,
    lots: Decimal,
    instrument_symbol: str,
) -> None:
    db.add(IBCommission(
        ib_id=ib.id,
        source_user_id=trader_user_id,
        source_trade_id=order_id,
        commission_type="trade_lot",
        amount=share,
        mlm_level=level,
        status="paid",
    ))
    ib.total_earned = (ib.total_earned or Decimal("0")) + share
    own = " (own trade)" if ib.user_id == trader_user_id else ""
    await _credit_ib(
        db, ib.user_id, share,
        f"IB commission L{level}{own}: {instrument_symbol} {lots} lots",
    )
    logger.info(f"IB commission L{level}: ${share:.2f} to {ib.referral_code} ({instrument_symbol} {lots} lots)")


async def _credit_ib(db: AsyncSession, ib_user_id: UUID, share: Decimal, description: str) -> None:
    """Pay `share` (USD) to an IB where a deposit would land: the wallet-bound
    trading account if they have one, else the main wallet. Crediting only a
    live trading account meant IBs without one were never paid. Rows are
    locked because the IB may be trading or transferring at the same time."""
    ib_account = (await db.execute(
        select(TradingAccount).where(
            TradingAccount.user_id == ib_user_id,
            TradingAccount.is_wallet_account.is_(True),
            TradingAccount.is_active.is_(True),
        ).limit(1).with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if ib_account is not None:
        credit = share
        ib_account.balance = (ib_account.balance or Decimal("0")) + credit
        ib_account.equity = ib_account.balance + (ib_account.credit or Decimal("0"))
        ib_account.free_margin = ib_account.equity - (ib_account.margin_used or Decimal("0"))
        db.add(Transaction(
            user_id=ib_user_id,
            account_id=ib_account.id,
            type="ib_commission",
            amount=credit,
            balance_after=ib_account.balance,
            description=description,
        ))
        return

    ib_user = (await db.execute(
        select(User).where(User.id == ib_user_id)
        .with_for_update().execution_options(populate_existing=True)
    )).scalar_one_or_none()
    if ib_user is None:
        return
    ib_user.main_wallet_balance = (ib_user.main_wallet_balance or Decimal("0")) + share
    db.add(Transaction(
        user_id=ib_user_id,
        account_id=None,
        type="ib_commission",
        amount=share,
        balance_after=ib_user.main_wallet_balance,
        description=description,
    ))


async def _get_parent_ib(ib: IBProfile, db: AsyncSession) -> IBProfile | None:
    if not ib.parent_ib_id:
        return None
    result = await db.execute(
        select(IBProfile).where(IBProfile.id == ib.parent_ib_id, IBProfile.is_active == True)
        .with_for_update().execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()
