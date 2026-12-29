"""Apply bonus offers to an approved deposit.

One implementation for every path that credits a deposit (admin approve,
OxaPay webhook, Razorpay capture, on-chain verifier). They used to carry four
copies of this loop, and all four paid the bonus straight into
main_wallet_balance as withdrawable cash, so an offer's lots_required was
never enforced.

Rules:
  * An offer with lots_required > 0 is held as an active UserBonus. Nothing
    reaches the wallet until wallet_service.release_bonuses_after_trade sees
    the user trade that many lots, and only then is it paid in.
  * An offer with lots_required == 0 has no wagering. It is paid into the
    wallet immediately (same as before) and recorded as a released UserBonus
    so it shows in the bonus history.
  * A "welcome" offer is given once per user. A "deposit" offer applies to
    every qualifying deposit.
  * An offer applies only to clients of its owner (owner_admin_id: NULL =
    platform clients, otherwise that sub-broker's clients).
  * starts_at / expires_at are TIMESTAMPTZ, so they are compared against an
    aware "now". A naive datetime.utcnow() raised on any offer with a date.

The caller owns the transaction: this only adds rows and mutates user_row.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import BonusOffer, Transaction, UserBonus


async def apply_deposit_bonuses(
    db: AsyncSession,
    *,
    user_row: Any,
    deposit: Any,
    created_by: Any = None,
) -> tuple[str, list[tuple[str, Decimal]]]:
    """Returns (notification suffix, [(offer name, bonus amount), ...])."""
    bonus_msg = ""
    applied: list[tuple[str, Decimal]] = []
    now = datetime.now(timezone.utc)
    amount = Decimal(str(deposit.amount or 0))
    if amount <= 0:
        return bonus_msg, applied

    from .tenant_scope import client_owner_id, owned_by
    owner = await client_owner_id(db, deposit.user_id)
    offers = (await db.execute(
        select(BonusOffer).where(
            # A sub-broker's clients get that sub-broker's offers; platform
            # clients get the platform's. Never across owners.
            owned_by(BonusOffer.owner_admin_id, owner),
            BonusOffer.is_active == True,  # noqa: E712
            BonusOffer.bonus_type.in_(["deposit", "welcome"]),
            BonusOffer.min_deposit <= amount,
        )
    )).scalars().all()

    for offer in offers:
        if offer.starts_at and offer.starts_at > now:
            continue
        if offer.expires_at and offer.expires_at < now:
            continue

        if offer.bonus_type == "welcome":
            already = (await db.execute(
                select(UserBonus.id).where(
                    UserBonus.user_id == deposit.user_id,
                    UserBonus.offer_id == offer.id,
                ).limit(1)
            )).scalar_one_or_none()
            if already:
                continue

        if offer.percentage and offer.percentage > 0:
            bonus_amount = amount * offer.percentage / Decimal("100")
        elif offer.fixed_amount and offer.fixed_amount > 0:
            bonus_amount = Decimal(str(offer.fixed_amount))
        else:
            continue
        if offer.max_bonus and bonus_amount > offer.max_bonus:
            bonus_amount = Decimal(str(offer.max_bonus))
        if bonus_amount <= 0:
            continue

        lots_required = Decimal(str(offer.lots_required or 0))
        bonus = UserBonus(
            user_id=deposit.user_id,
            offer_id=offer.id,
            amount=bonus_amount,
            lots_traded=Decimal("0"),
            lots_required=lots_required,
            status="active" if lots_required > 0 else "released",
            released_at=None if lots_required > 0 else now,
        )
        db.add(bonus)

        if lots_required > 0:
            bonus_msg = (
                f" + ${float(bonus_amount):.2f} bonus ({offer.name}), "
                f"unlocked after {float(lots_required):g} lots traded"
            )
        else:
            await db.flush()
            user_row.main_wallet_balance = (user_row.main_wallet_balance or Decimal("0")) + bonus_amount
            db.add(Transaction(
                user_id=deposit.user_id,
                account_id=None,
                type="bonus",
                amount=bonus_amount,
                balance_after=user_row.main_wallet_balance,
                reference_id=bonus.id,
                description=f"Bonus: {offer.name} ({offer.percentage or 0}%)",
                created_by=created_by,
            ))
            bonus_msg = f" + ${float(bonus_amount):.2f} bonus ({offer.name})"
        applied.append((offer.name, bonus_amount))

    return bonus_msg, applied
