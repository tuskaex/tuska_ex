"""Admin edit / delete of deposits and withdrawals, with the client's balance
following the change.

Where the money went is read from the ledger rows the deposit / withdrawal
wrote (transactions.reference_id = its id): a trading account (account_id set)
or the main wallet (account_id NULL). So the correction lands exactly where the
original movement did, whichever path created it (approval, wallet-account
pre-debit at request time, refund on reject).

- Edit amount: the ledger row's amount and the balance move by the difference.
- Delete: every linked ledger row is reversed and removed, then the record.
- A pending record without ledger rows only changes the record.
- Every change is in the admin audit log with the old and new values.
- Refused when the balance would go below zero (deduct funds instead).
"""
import uuid
from decimal import Decimal
from typing import Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.models import Deposit, Withdrawal, Transaction, TradingAccount, User
from dependencies import write_audit_log

DEPOSIT_TX_TYPES = ("deposit",)
WITHDRAWAL_TX_TYPES = ("withdrawal", "withdrawal_refund")


class EditAmountRequest(BaseModel):
    amount: float = Field(gt=0)
    reason: Optional[str] = Field(default=None, max_length=500)


def _d(x) -> Decimal:
    return Decimal(str(x or 0))


async def _linked(db: AsyncSession, ref_id: uuid.UUID, types: tuple) -> list[Transaction]:
    return (await db.execute(
        select(Transaction).where(Transaction.reference_id == ref_id, Transaction.type.in_(types))
        .order_by(Transaction.created_at)
    )).scalars().all()


async def _apply(db: AsyncSession, user_id, account_id, delta: Decimal) -> dict:
    """Move a balance by delta; returns what changed for the audit log."""
    if delta == 0:
        return {}
    if account_id:
        acc = (await db.execute(
            select(TradingAccount).where(TradingAccount.id == account_id).with_for_update()
        )).scalar_one_or_none()
        if acc is None:
            raise HTTPException(status_code=400, detail="The trading account this money went to no longer exists.")
        new_bal = _d(acc.balance) + delta
        if new_bal < 0:
            raise HTTPException(
                status_code=400,
                detail=f"Account {acc.account_number} would go to {new_bal:.2f}. Its balance is {_d(acc.balance):.2f}; "
                       "deduct the difference first or choose a smaller change.",
            )
        old = _d(acc.balance)
        acc.balance = new_bal
        acc.equity = _d(acc.equity) + delta
        acc.free_margin = _d(acc.free_margin) + delta
        return {"where": f"account {acc.account_number}", "balance_before": float(old), "balance_after": float(new_bal)}
    user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=400, detail="User not found")
    old = _d(user.main_wallet_balance)
    new_bal = old + delta
    if new_bal < 0:
        raise HTTPException(
            status_code=400,
            detail=f"The main wallet would go to {new_bal:.2f}. Its balance is {old:.2f}; "
                   "deduct the difference first or choose a smaller change.",
        )
    user.main_wallet_balance = new_bal
    return {"where": "main wallet", "balance_before": float(old), "balance_after": float(new_bal)}


async def _edit(kind: str, row, txs: list[Transaction], new_amount: Decimal, sign: int,
                admin_id, reason, ip_address, db: AsyncSession) -> dict:
    old_amount = _d(row.amount)
    if new_amount == old_amount:
        raise HTTPException(status_code=400, detail="The amount is the same.")
    refunds = [t for t in txs if t.type == "withdrawal_refund"]
    primary = [t for t in txs if t.type in ("deposit", "withdrawal")]
    if refunds:
        raise HTTPException(status_code=400, detail=f"This {kind} was refunded; delete it instead of editing.")
    if len(primary) > 1:
        raise HTTPException(status_code=400, detail=f"This {kind} has {len(primary)} ledger rows; edit is not safe, delete it instead.")
    moved = {}
    if primary:
        tx = primary[0]
        new_tx_amount = Decimal(sign) * new_amount
        delta = new_tx_amount - _d(tx.amount)
        moved = await _apply(db, row.user_id, tx.account_id, delta)
        tx.amount = new_tx_amount
        if tx.balance_after is not None:
            tx.balance_after = _d(tx.balance_after) + delta
    row.amount = new_amount
    await write_audit_log(
        db, admin_id, f"edit_{kind}", kind, row.id,
        old_values={"amount": float(old_amount), "status": row.status},
        new_values={"amount": float(new_amount), "reason": reason or "", **moved},
        ip_address=ip_address,
    )
    await db.commit()
    return {"message": f"{kind.capitalize()} updated", "id": str(row.id), "amount": float(new_amount),
            "balance_change": moved or None}


async def _delete(kind: str, row, txs: list[Transaction], admin_id, reason, ip_address, db: AsyncSession) -> dict:
    moved = []
    # Reverse per destination (account / main wallet).
    by_target: dict = {}
    for t in txs:
        by_target.setdefault(t.account_id, Decimal("0"))
        by_target[t.account_id] += _d(t.amount)
    for account_id, net in by_target.items():
        if net != 0:
            moved.append(await _apply(db, row.user_id, account_id, -net))
    snapshot = {
        "user_id": str(row.user_id), "amount": float(_d(row.amount)), "status": row.status,
        "currency": getattr(row, "currency", None), "method": getattr(row, "method", None),
        "created_at": row.created_at.isoformat() if getattr(row, "created_at", None) else None,
        "ledger_rows": [{"type": t.type, "amount": float(_d(t.amount)),
                         "account_id": str(t.account_id) if t.account_id else None} for t in txs],
    }
    for t in txs:
        await db.delete(t)
    await db.delete(row)
    await write_audit_log(
        db, admin_id, f"delete_{kind}", kind, row.id,
        old_values=snapshot, new_values={"deleted": True, "reason": reason or "", "balance_changes": moved},
        ip_address=ip_address,
    )
    await db.commit()
    return {"message": f"{kind.capitalize()} deleted", "id": str(row.id), "balance_changes": moved}


async def _load(db: AsyncSession, model, row_id: uuid.UUID, kind: str):
    row = (await db.execute(select(model).where(model.id == row_id).with_for_update())).scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail=f"{kind.capitalize()} not found")
    return row


async def edit_deposit(deposit_id: uuid.UUID, body: EditAmountRequest, admin_id, ip_address, db: AsyncSession) -> dict:
    row = await _load(db, Deposit, deposit_id, "deposit")
    txs = await _linked(db, row.id, DEPOSIT_TX_TYPES)
    return await _edit("deposit", row, txs, _d(body.amount), +1, admin_id, body.reason, ip_address, db)


async def delete_deposit(deposit_id: uuid.UUID, reason: str | None, admin_id, ip_address, db: AsyncSession) -> dict:
    row = await _load(db, Deposit, deposit_id, "deposit")
    txs = await _linked(db, row.id, DEPOSIT_TX_TYPES)
    return await _delete("deposit", row, txs, admin_id, reason, ip_address, db)


async def edit_withdrawal(withdrawal_id: uuid.UUID, body: EditAmountRequest, admin_id, ip_address, db: AsyncSession) -> dict:
    row = await _load(db, Withdrawal, withdrawal_id, "withdrawal")
    if row.status in ("rejected", "cancelled"):
        raise HTTPException(status_code=400, detail=f"This withdrawal is {row.status}; delete it instead of editing.")
    txs = await _linked(db, row.id, WITHDRAWAL_TX_TYPES)
    return await _edit("withdrawal", row, txs, _d(body.amount), -1, admin_id, body.reason, ip_address, db)


async def delete_withdrawal(withdrawal_id: uuid.UUID, reason: str | None, admin_id, ip_address, db: AsyncSession) -> dict:
    row = await _load(db, Withdrawal, withdrawal_id, "withdrawal")
    txs = await _linked(db, row.id, WITHDRAWAL_TX_TYPES)
    return await _delete("withdrawal", row, txs, admin_id, reason, ip_address, db)
