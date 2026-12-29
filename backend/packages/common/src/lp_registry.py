"""LP registry: the liquidity providers the platform can connect to.

LPs are added, changed and removed by the technical team from the server,
with this command. The admin panel (LP Connection) only shows the LPs added
here in a dropdown, and the one the admin selects becomes the active LP.
On TuskaEx the pricing session is held by the market-data service and the
trading session by TuskaEx's PrimeXM hub (/opt/primexm-hub-tuskaex). Both
follow the active LP within ~10 seconds: market-data reads it from this
table, the hub polls gateway GET /api/lp/active-config.

Run it inside the gateway container (it holds LP_SECRETS_KEY). The LP's
connection JSON is read from stdin, so passwords never appear on a command
line or in shell history:

  C="docker exec -i -w /app tuskaex-gateway-1 python -m packages.common.src.lp_registry"
  $C list
  $C add --name "PrimeXM Two" [--account NAME] [--notes TEXT] < lp.json
  $C update --name "PrimeXM Two" [--rename NEW] [--account NAME] [--notes TEXT] [--connection < lp.json]
  $C remove --name "PrimeXM Two"
  $C activate --name "PrimeXM Two"      # same as selecting it in the admin panel
  $C deactivate                         # no LP: the hub stops its LP sessions

lp.json is the file the LP sends, e.g. PrimeXM's
  {"Pricing": {"SocketConnectHost": ..., "SocketConnectPort": ..., "SenderCompID": ...,
               "TargetCompID": ..., "LoginUsername": ..., "LoginPassword": ..., "SocketUseSSL": "N"},
   "Trading": {... same ..., "SocketUseSSL": "Y"}}
or the same in this module's own field names (pricing/trading → host, port,
sender_comp_id, target_comp_id, username, password, ssl, account). A side
that is missing is stored disabled.

Safety rule: the active LP may not change (switch, deactivate, or new
connection details) while any open position is hedged at the LP. Those
positions must be closed at the same LP that opened them.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src.lp_secrets import encrypt_secret
from packages.common.src.models import LPConnection, Position, PositionStatus

PROVIDERS = {
    "primexm_fix44": "FIX 4.4 — PrimeXM XCore",
}

_HOST_OK = re.compile(r"^[A-Za-z0-9.\-]{1,255}$")
_COMP_ID_OK = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_ACCOUNT_OK = re.compile(r"^[A-Za-z0-9_.\- ]{0,128}$")

# PrimeXM's connection export → our field names
_PXM_KEYS = {
    "SocketConnectHost": "host", "SocketConnectPort": "port",
    "SenderCompID": "sender_comp_id", "TargetCompID": "target_comp_id",
    "LoginUsername": "username", "LoginPassword": "password",
    "SocketUseSSL": "ssl", "Account": "account",
}


class LPRegistryError(ValueError):
    """A request the registry refuses; the message says why."""


def _truthy(v) -> bool:
    if isinstance(v, bool):
        return v
    return str(v or "").strip().lower() in ("1", "true", "yes", "y", "on")


def parse_connection_json(raw: dict) -> dict:
    """The LP's JSON (PrimeXM export or our own field names) → validated
    column values for both sessions, passwords encrypted."""
    if not isinstance(raw, dict):
        raise LPRegistryError("the connection JSON must be an object")
    out: dict = {}
    for side in ("pricing", "trading"):
        src = raw.get(side) or raw.get(side.capitalize())
        if src is None:
            out.update({f"{side}_enabled": False, f"{side}_host": "", f"{side}_port": 0,
                        f"{side}_sender_comp_id": "", f"{side}_target_comp_id": "",
                        f"{side}_username": "", f"{side}_password_enc": "",
                        f"{side}_ssl": side == "trading"})
            if side == "trading":
                out["trading_account"] = ""
            continue
        if not isinstance(src, dict):
            raise LPRegistryError(f"{side}: must be an object")
        s = {_PXM_KEYS.get(k, k): v for k, v in src.items()}
        host = str(s.get("host") or "").strip()
        try:
            port = int(s.get("port") or 0)
        except (TypeError, ValueError):
            raise LPRegistryError(f"{side}: port must be a number")
        sender = str(s.get("sender_comp_id") or "").strip()
        target = str(s.get("target_comp_id") or "").strip()
        username = str(s.get("username") or "").strip()
        password = str(s.get("password") or "")
        if not _HOST_OK.match(host):
            raise LPRegistryError(f"{side}: a valid host is required")
        if not (1 <= port <= 65535):
            raise LPRegistryError(f"{side}: port must be 1-65535")
        if not _COMP_ID_OK.match(sender) or not _COMP_ID_OK.match(target):
            raise LPRegistryError(f"{side}: SenderCompID and TargetCompID are required (letters, digits, _ . -)")
        if not (1 <= len(username) <= 128):
            raise LPRegistryError(f"{side}: username is required")
        if not (1 <= len(password) <= 256):
            raise LPRegistryError(f"{side}: password is required")
        out.update({
            f"{side}_enabled": _truthy(s.get("enabled", True)), f"{side}_host": host, f"{side}_port": port,
            f"{side}_sender_comp_id": sender, f"{side}_target_comp_id": target,
            f"{side}_username": username, f"{side}_password_enc": encrypt_secret(password),
            f"{side}_ssl": _truthy(s.get("ssl", side == "trading")),
        })
        if side == "trading":
            account = str(s.get("account") or "").strip()
            if not _ACCOUNT_OK.match(account):
                raise LPRegistryError("trading: account name has invalid characters")
            out["trading_account"] = account
    if not out["pricing_enabled"] and not out["trading_enabled"]:
        raise LPRegistryError("the JSON has neither a Pricing nor a Trading session")
    return out


async def open_hedged_positions(db: AsyncSession) -> int:
    """Open positions whose hedge sits at the current LP."""
    return int(await db.scalar(
        select(func.count()).select_from(Position).where(
            Position.lp_hedged.is_(True),
            Position.status.in_([PositionStatus.OPEN, PositionStatus.PARTIALLY_CLOSED]),
        )
    ) or 0)


async def require_no_hedged(db: AsyncSession, action: str) -> None:
    n = await open_hedged_positions(db)
    if n:
        raise LPRegistryError(f"Cannot {action}: {n} open position(s) are hedged at the current LP. "
                              "They must be closed at the same LP first.")


async def active_lp(db: AsyncSession) -> Optional[LPConnection]:
    return (await db.execute(select(LPConnection).where(LPConnection.is_active.is_(True)))).scalars().first()


async def set_active(db: AsyncSession, row: Optional[LPConnection]) -> Optional[LPConnection]:
    """Make `row` the only active LP (None = no LP). Returns the previous one.
    Caller commits."""
    previous = await active_lp(db)
    if (previous and row and previous.id == row.id) or (previous is None and row is None):
        return previous
    await require_no_hedged(db, "switch the LP" if row else "deactivate the LP")
    await db.execute(update(LPConnection).where(LPConnection.is_active.is_(True)).values(is_active=False))
    await db.flush()
    if row is not None:
        row.is_active = True
        row.activated_at = datetime.now(timezone.utc)
    return previous


# ── command line ────────────────────────────────────────────────────────
async def _by_name(db: AsyncSession, name: str) -> LPConnection:
    row = (await db.execute(
        select(LPConnection).where(func.lower(LPConnection.name) == name.strip().lower())
    )).scalars().first()
    if row is None:
        raise LPRegistryError(f"no LP named {name!r} (see: list)")
    return row


def _check_name(name: str) -> str:
    name = (name or "").strip()
    if not (1 <= len(name) <= 100):
        raise LPRegistryError("--name is required (max 100 characters)")
    return name


def _read_stdin_json() -> dict:
    if sys.stdin is None or sys.stdin.isatty():
        raise LPRegistryError("pipe the LP's connection JSON in on stdin (… < lp.json)")
    try:
        return json.loads(sys.stdin.read())
    except json.JSONDecodeError as exc:
        raise LPRegistryError(f"stdin is not valid JSON: {exc}")


def _describe(r: LPConnection) -> str:
    def side(p):
        if not getattr(r, f"{p}_enabled"):
            return f"{p}: off"
        tls = " TLS" if getattr(r, f"{p}_ssl") else ""
        return (f"{p}: {getattr(r, f'{p}_sender_comp_id')}→{getattr(r, f'{p}_target_comp_id')} "
                f"@ {getattr(r, f'{p}_host')}:{getattr(r, f'{p}_port')}{tls}")
    acct = f" | account: {r.trading_account}" if r.trading_account else ""
    return f"{'* ACTIVE ' if r.is_active else '         '}{r.name} | {side('pricing')} | {side('trading')}{acct}"


async def _run(args) -> int:
    from packages.common.src.database import AsyncSessionLocal

    async with AsyncSessionLocal() as db:
        if args.cmd == "list":
            rows = (await db.execute(select(LPConnection).order_by(LPConnection.created_at))).scalars().all()
            if not rows:
                print("No LPs yet. Add one with: add --name NAME < lp.json")
            for r in rows:
                print(_describe(r))
            print(f"open positions hedged at the active LP: {await open_hedged_positions(db)}")
            return 0

        if args.cmd == "add":
            name = _check_name(args.name)
            if (await db.execute(select(LPConnection.id).where(
                    func.lower(LPConnection.name) == name.lower()))).first():
                raise LPRegistryError(f"an LP named {name!r} already exists (use update)")
            values = parse_connection_json(_read_stdin_json())
            if args.account is not None:
                values["trading_account"] = args.account.strip()
            now = datetime.now(timezone.utc)
            row = LPConnection(id=uuid.uuid4(), name=name, provider="primexm_fix44",
                               notes=(args.notes or "")[:2000], is_active=False,
                               created_at=now, updated_at=now, **values)
            db.add(row)
            await db.commit()
            print("added:", _describe(row))
            print("It now appears in Admin → LP Connection; select it there to make it active.")
            return 0

        if args.cmd == "update":
            row = await _by_name(db, args.name)
            # Which trading book the LP's hedges sit in. Changing it on the
            # active LP would send the closes of open hedges somewhere else.
            book_before = (row.trading_enabled, row.trading_host, row.trading_sender_comp_id,
                           row.trading_target_comp_id)
            changed_connection = False
            if args.connection:
                values = parse_connection_json(_read_stdin_json())
                if not values.get("trading_account"):
                    values.pop("trading_account", None)  # keep the current account unless the JSON names one
                for k, v in values.items():
                    setattr(row, k, v)
                changed_connection = True
            if args.account is not None:
                if not _ACCOUNT_OK.match(args.account.strip()):
                    raise LPRegistryError("--account has invalid characters")
                changed_connection = changed_connection or args.account.strip() != (row.trading_account or "")
                row.trading_account = args.account.strip()
            book_after = (row.trading_enabled, row.trading_host, row.trading_sender_comp_id,
                          row.trading_target_comp_id)
            if row.is_active and book_after != book_before:
                await require_no_hedged(db, "move the active LP to another trading session")
            if args.rename:
                new = _check_name(args.rename)
                clash = (await db.execute(select(LPConnection.id).where(
                    func.lower(LPConnection.name) == new.lower(), LPConnection.id != row.id))).first()
                if clash:
                    raise LPRegistryError(f"an LP named {new!r} already exists")
                row.name = new
            if args.notes is not None:
                row.notes = args.notes[:2000]
            row.updated_at = datetime.now(timezone.utc)
            await db.commit()
            print("updated:", _describe(row))
            if row.is_active and changed_connection:
                print("This is the active LP: the hub reconnects with the new details within ~10 s.")
            return 0

        if args.cmd == "remove":
            row = await _by_name(db, args.name)
            if row.is_active:
                raise LPRegistryError("this LP is active: select another LP in the admin panel "
                                      "(or run deactivate) before removing it")
            await db.delete(row)
            await db.commit()
            print("removed:", row.name)
            return 0

        if args.cmd == "activate":
            row = await _by_name(db, args.name)
            previous = await set_active(db, row)
            await db.commit()
            print(f"active LP: {row.name} (was: {previous.name if previous else 'none'})")
            return 0

        if args.cmd == "deactivate":
            previous = await set_active(db, None)
            await db.commit()
            print(f"no LP is active now (was: {previous.name if previous else 'none'})")
            return 0
    return 2


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="lp_registry", description="Add and manage the platform's LPs.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="show all LPs (no passwords)")
    a = sub.add_parser("add", help="add an LP; its connection JSON comes on stdin")
    a.add_argument("--name", required=True)
    a.add_argument("--account", help="LP connector account name (PrimeXM Position Report)")
    a.add_argument("--notes")
    u = sub.add_parser("update", help="change an LP")
    u.add_argument("--name", required=True)
    u.add_argument("--rename")
    u.add_argument("--account")
    u.add_argument("--notes")
    u.add_argument("--connection", action="store_true", help="replace the connection details from stdin JSON")
    r = sub.add_parser("remove", help="delete an LP that is not active")
    r.add_argument("--name", required=True)
    ac = sub.add_parser("activate", help="make an LP active (same as the admin dropdown)")
    ac.add_argument("--name", required=True)
    sub.add_parser("deactivate", help="no active LP")
    args = p.parse_args(argv)
    try:
        return asyncio.run(_run(args))
    except LPRegistryError as exc:
        print("error:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
