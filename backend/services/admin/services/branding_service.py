"""White-label branding — logo storage, tenant profile, per-tenant SMTP config.

Gated by settings.BRANDING_ENABLED. With the flag off every route here answers
503 and nothing else in the platform reads these columns.

Storage follows banner_service exactly: an env-configured directory, a
uuid4 filename (never the client's), path-safety on the way back out, and a
FileResponse route — this repo mounts no StaticFiles anywhere. The one
difference is that uploads also go through file_validation.validate_upload,
which sniffs magic bytes; banners only check the declared Content-Type, and a
JPEG-header polyglot would otherwise be hostable from our origin.
"""
import asyncio
import logging
import os
import re
import secrets
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from packages.common.src import tenant_hosts as _tenant_hosts
from packages.common.src.config import get_settings
from packages.common.src.file_validation import validate_upload
from packages.common.src.models import User
from packages.common.src.path_safety import PathTraversalError, safe_join_under_base

logger = logging.getLogger("admin.branding_service")

MEDIA_PATH_PREFIX = "/api/v1/admin/branding/media"
ALLOWED_EXT = {".png", ".jpg", ".jpeg", ".webp"}
MAX_LOGO_BYTES = 2 * 1024 * 1024

# Roles that own a brand. A client never does — it inherits from its tenant.
BRAND_OWNER_ROLES = ("sub_admin", "super_admin")

# Custom-domain lifecycle. Module-level strings rather than an enum so a new
# state needs no migration — the column is a plain VARCHAR.
STATUS_PENDING_DNS = "PENDING_DNS"
STATUS_DNS_VERIFIED = "DNS_VERIFIED"
STATUS_PROVISIONING = "PROVISIONING"
STATUS_READY = "READY"
STATUS_FAILED = "FAILED"

# Labels a tenant may not use for their app or admin host: they collide with
# hosts we serve ourselves, or with paths the apps already own.
RESERVED_LABELS = {"www", "api", "admin", "static", "uploads", "cdn", "mail"}

_DOMAIN_RE = re.compile(
    r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$"
)
_LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")


def _upload_dir() -> Path:
    # Must never raise — this module is imported at startup, so anything that
    # throws here takes the whole admin API down. That includes working out the
    # fallback path: in the container this file sits at /app/services/, which
    # has fewer parents than a source checkout, and an over-deep parents[] index
    # is an IndexError long before any filesystem call happens.
    env = os.environ.get("BRANDING_UPLOAD_DIR", "").strip()
    if env:
        p = Path(env)
    else:
        here = Path(__file__).resolve()
        root = next(
            (a for a in here.parents if (a / "uploads").is_dir()),
            here.parent,
        )
        p = root / "uploads" / "branding"
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        logger.warning(
            "Branding upload dir %s is not usable (%s). Logo upload/serve will "
            "fail until it is writable; the rest of the admin API is unaffected.",
            p, e,
        )
    return p


UPLOAD_DIR = _upload_dir()


def _ensure_writable() -> Path:
    try:
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        logger.error("Branding upload dir %s unusable: %s", UPLOAD_DIR, e)
        raise HTTPException(
            status_code=500,
            detail="Branding storage is not writable on the server.",
        )
    return UPLOAD_DIR


def assert_enabled() -> None:
    """503 rather than 404 — the routes exist, the feature is switched off."""
    if not get_settings().BRANDING_ENABLED:
        raise HTTPException(
            status_code=503,
            detail="White-label branding is not enabled on this platform.",
        )


def assert_may_manage_branding(admin: User) -> None:
    """Who may CONFIGURE branding — deliberately narrower than who OWNS one.

    A sub_admin still owns a brand: their row carries it and every client in
    their pool renders it, which is what BRAND_OWNER_ROLES above and
    resolve_branding_owner still mean. What changed is that they no longer
    configure it themselves — the platform owner sets a tenant's brand up for
    them, through /sub-admins/{id}/branding.

    Do not fold these two ideas back into one check. Widening this to
    BRAND_OWNER_ROLES hands self-serve back to tenants; narrowing
    BRAND_OWNER_ROLES instead would stop their clients resolving a brand at
    all, which looks like the branding silently switching off.
    """
    if admin.role != "super_admin":
        raise HTTPException(
            status_code=403,
            detail="Only the platform owner configures branding.",
        )


def _refuse_platform_row(target: User, *, setting: bool = True) -> None:
    """A brand written to a super-admin's row is data nothing can ever read.

    Two independent paths decide whose brand a page wears, and neither can
    reach this row:

      - `find_by_domain` matches on `custom_domain`, and `connect_domain`
        refuses to give a super-admin one — the domain would sit on the
        platform pool's row and swallow the tenant's signups.
      - `resolve_branding_owner` returns None for a platform-pool client
        (`assigned_admin_id IS NULL`), which means "no branding", and the
        frontend falls back to its compiled-in TuskaEx assets.

    So the write silently succeeded, the screen showed the new logo back, and
    the tenant's own domain stayed unbranded. That happened three times before
    anyone connected the two facts, because nothing anywhere reported it.

    `update_smtp` has refused this row from the start, for the same shape of
    reason. This is the identity half of that guard, arriving late.

    Clearing is deliberately still allowed — hence `setting`. Rows branded
    before this guard existed still carry a tenant's name and logo, and
    refusing every write would strand that data with no way to remove it from
    any screen.
    HISTORY, and why this no longer refuses anything: the reasoning above was
    correct for as long as nothing read the platform row. `find_platform_brand`
    now does, and `/api/v1/public/branding/platform` serves it, so a logo set
    here appears in the browser tab on tuskaex.com, admin.tuskaex.com and
    trade.tuskaex.com and in the admin sidebar. The row means something, so
    writing to it is allowed.

    What has NOT changed is the domain rule. `connect_domain` still refuses a
    super-admin outright, and for the reason this guard was originally written:
    a custom domain on the platform row sends every signup on it into the
    platform pool while rendering perfectly, and the tenant's Users page stays
    empty. That check lives in connect_domain and is untouched.

    Kept as a no-op rather than deleted so the three call sites keep reading as
    a deliberate decision, and so this note stays next to the thing it explains.
    """
    return


def load_brand_owner_sync(row: User | None) -> User:
    """The tenant row a super-admin is acting on, validated as a brand owner."""
    if row is None or row.role not in BRAND_OWNER_ROLES:
        raise HTTPException(status_code=404, detail="Sub-admin not found")
    return row


# ─── Read ────────────────────────────────────────────────────────────────

def to_profile(row: User) -> dict:
    """The tenant's own view. Includes SMTP host/user/from so the form can show
    what is configured, and a boolean for the password — never the password."""
    return {
        "id": str(row.id),
        "email": row.email,
        "brand_name": row.brand_name,
        "logo_url": row.logo_url,
        "support_email": row.support_email,
        "support_whatsapp": row.support_whatsapp,
        "brand_color": row.brand_color,
        "admin_color": row.admin_color,
        "website_enabled": bool(getattr(row, "website_enabled", False)),
        "company_legal_name": row.company_legal_name,
        "company_address": row.company_address,
        "website_headline": row.website_headline,
        "website_subheadline": row.website_subheadline,
        "website_about": row.website_about,
        "website_template": row.website_template,
        "website_seed": row.website_seed,
        "smtp_host": row.smtp_host,
        "smtp_port": row.smtp_port,
        "smtp_user": row.smtp_user,
        "smtp_from": row.smtp_from,
        "smtp_tls": bool(row.smtp_tls),
        "smtp_password_set": bool(row.smtp_password),
        "smtp_configured": bool(row.smtp_host and row.smtp_from),
    }


async def get_my_branding(*, admin: User, db: AsyncSession) -> dict:
    assert_enabled()
    assert_may_manage_branding(admin)
    out = to_profile(admin)
    # Whether a brand written here would ever be rendered. True everywhere now:
    # a tenant's row is resolved by domain, and the platform's own row by
    # `find_platform_brand`, which the public /branding/platform endpoint and
    # both apps' /brand/icon routes read. Kept in the payload because the form
    # still branches on it and a future row type might not be brandable.
    out["brandable"] = True
    # SMTP is NOT covered by that. `update_smtp` still refuses a super_admin
    # row, and for a reason that has not changed: the PLATFORM's own mail
    # account belongs in the environment, where no admin screen can edit it.
    # Its own flag, because the form used to disable those buttons on
    # `brandable` and would otherwise have started offering a guaranteed 400.
    out["smtp_editable"] = admin.role != "super_admin"
    code = await ensure_public_code(admin, db)
    out["public_code"] = code
    out["referral_link"] = referral_link(code)
    out["domain"] = domain_payload(admin)
    # Whether THIS caller may connect a domain to their own row. Derived from
    # the same condition connect_domain enforces rather than re-deriving the
    # role in the browser, so the form and the guard can never disagree.
    #
    # A super-admin cannot: the domain would sit on the platform pool's row and
    # silently swallow the tenant's signups. The page uses this to offer the
    # assign-to-a-tenant flow instead of a form whose only possible outcome is
    # a 400.
    out["domain"]["connectable"] = admin.role != "super_admin"
    return out


async def find_platform_brand(db: AsyncSession) -> User | None:
    """The row carrying TuskaEx's own brand, or None to use the bundled assets.

    There is more than one super_admin on a real installation, and nothing marks
    one of them as "the platform". Rather than invent a flag, this picks the row
    that actually carries a brand — a logo or a name — and, if several do, the
    most recently updated one. Whoever set it last wins, which is what an
    operator means by setting it.

    None is a normal answer, not a failure: it means nobody has uploaded
    anything and the apps should use their compiled-in TuskaEx assets.
    """
    rows = (await db.execute(
        select(User).where(
            User.role == "super_admin",
            or_(User.logo_url.isnot(None), User.brand_name.isnot(None)),
        )
    )).scalars().all()
    if not rows:
        return None
    def _touched(row: User) -> float:
        # Coerced to a float rather than compared as datetimes: a naive value
        # and an aware one raise TypeError when compared, and this must never
        # be the thing that 500s a favicon request.
        d = row.updated_at or row.created_at
        try:
            return d.timestamp() if d is not None else 0.0
        except (AttributeError, OSError, ValueError):
            return 0.0

    # Prefer a row with an actual logo; then the most recently touched.
    rows.sort(key=lambda r: (r.logo_url is not None, _touched(r)), reverse=True)
    return rows[0]


async def find_platform_color(db: AsyncSession) -> str | None:
    """TuskaEx's own theme colour, or None for the compiled-in red.

    Looked up separately from `find_platform_brand`: that one prefers the row
    with a logo, and the operator who sets a colour on the Platform brand page
    may be a different super-admin from whoever uploaded the logo. Of the rows
    that carry a colour, the most recently updated wins.
    """
    rows = (await db.execute(
        select(User).where(User.role == "super_admin", User.brand_color.isnot(None))
    )).scalars().all()
    if not rows:
        return None

    def _touched(row: User) -> float:
        d = row.updated_at or row.created_at
        try:
            return d.timestamp() if d is not None else 0.0
        except (AttributeError, OSError, ValueError):
            return 0.0

    return max(rows, key=_touched).brand_color


async def resolve_branding_owner(user: User, db: AsyncSession) -> User | None:
    """Which row carries the brand for this user.

    A tenant owns its own; a client inherits from `assigned_admin_id`. Returns
    None for a platform-pool client, which means "no branding" — the caller
    falls back to the platform defaults.
    """
    if user.role in BRAND_OWNER_ROLES:
        return user
    if not user.assigned_admin_id:
        return None
    result = await db.execute(select(User).where(User.id == user.assigned_admin_id))
    return result.scalar_one_or_none()


def to_public_payload(owner: User | None) -> dict:
    """What an unauthenticated caller may see. No SMTP, no email, no ids."""
    if owner is None:
        return {"brand_name": None, "logo_url": None,
                "support_email": None, "support_whatsapp": None,
                "brand_color": None, "admin_color": None,
                "website_enabled": False, "company_legal_name": None, "company_address": None,
                "website_headline": None, "website_subheadline": None, "website_about": None,
                "website_template": None, "website_seed": None}
    return {
        "brand_name": owner.brand_name,
        "logo_url": owner.logo_url,
        "support_email": owner.support_email,
        "support_whatsapp": owner.support_whatsapp,
        "brand_color": owner.brand_color,
        "admin_color": owner.admin_color,
        # The website's footer, contact and legal pages name these.
        "website_enabled": bool(getattr(owner, "website_enabled", False)),
        "company_legal_name": owner.company_legal_name,
        "company_address": owner.company_address,
        "website_headline": owner.website_headline,
        "website_subheadline": owner.website_subheadline,
        "website_about": owner.website_about,
        "website_template": owner.website_template,
        "website_seed": owner.website_seed,
    }


async def tenant_public_payload(owner: User | None, db: AsyncSession) -> dict:
    """to_public_payload for a tenant, with the platform logo as a fallback.

    The platform owner asked for this: a broker who has not uploaded a logo of
    their own shows the logo set on Admin → Platform brand, instead of their
    name as plain text. A broker's own logo always wins. An unknown domain
    (owner None) still gets nulls — nothing is shown for a host nobody owns.
    """
    payload = to_public_payload(owner)
    # Whether this host belongs to a live broker at all. The apps serve nothing
    # on a domain whose broker was deleted or suspended.
    payload["active"] = owner is not None
    # Their public code: the broker's website names its desktop-terminal
    # download after it, and the installer reads it back (desk_terminal).
    payload["public_code"] = (await ensure_public_code(owner, db)) if owner is not None else None
    # Where sign-in and the client area live when the website has the apex to
    # itself (app subdomain + website on): the trader app keeps the apex and
    # www for the site and sends everything else here. None = one host does all.
    payload["app_host"] = (
        f"{owner.app_subdomain}.{owner.custom_domain}"
        if owner is not None and owner.custom_domain and owner.app_subdomain
        and owner.website_enabled else None
    )
    if owner is not None and not payload["logo_url"]:
        platform = await find_platform_brand(db)
        if platform is not None and platform.logo_url:
            payload["logo_url"] = platform.logo_url
    return payload


# ─── Write ───────────────────────────────────────────────────────────────

# Designs of the sub-broker website template (trader app src/site/themes.ts).
WEBSITE_TEMPLATES = ("light", "dark", "bold", "minimal", "soft", "corporate")


async def next_website_seed(db: AsyncSession) -> int:
    """A website variant number no broker has had before. Unique numbers give
    unique sites (ux_users_website_seed enforces it among current brokers).

    From a sequence (0085), not max+1: with max+1 a deleted broker's number
    went to the next new one, and the new broker's site came out word for
    word the deleted broker's (HighTrade -> tradersx.us). Kept above the
    current maximum in case a number was ever set by hand.
    """
    from sqlalchemy import func, text
    top = int((await db.execute(select(func.max(User.website_seed)))).scalar() or 0)
    try:
        # Savepoint: before 0085 has run the sequence is missing, and the
        # failed statement must not abort the caller's transaction.
        async with db.begin_nested():
            n = int((await db.execute(text("SELECT nextval('users_website_seed_seq')"))).scalar())
    except Exception:
        return top + 1
    if n <= top:
        n = top + 1
        await db.execute(text("SELECT setval('users_website_seed_seq', :n)"), {"n": n})
    return n

_HEX_COLOR = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def normalize_brand_color(value: str | None) -> str | None:
    """`#RGB` / `#RRGGBB` (hash optional) to uppercase `#RRGGBB`.

    Returns None for an empty string, which callers treat as "clear". Anything
    else is a 400: the value is injected into CSS on the tenant's domain, so
    only a strict hex colour may ever be stored.
    """
    v = (value or "").strip()
    if not v:
        return None
    m = _HEX_COLOR.match(v)
    if not m:
        raise HTTPException(
            status_code=400,
            detail="Theme colour must be a hex colour such as #D60101.",
        )
    h = m.group(1)
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return "#" + h.upper()


async def update_branding(
    *, admin: User, brand_name: str | None, support_email: str | None,
    support_whatsapp: str | None, db: AsyncSession, owner: User | None = None,
    brand_color: str | None = None,
    admin_color: str | None = None,
    website_enabled: bool | None = None,
    company_legal_name: str | None = None,
    company_address: str | None = None,
    website_headline: str | None = None,
    website_subheadline: str | None = None,
    website_about: str | None = None,
    website_template: str | None = None,
    website_reshuffle: bool | None = None,
) -> dict:
    """`admin` is who is asking; `owner` is whose row is written.

    They are the same for the platform's own brand and differ when the owner
    sets a tenant's up. Splitting them is what lets one implementation serve
    both — the alternative was a super-admin impersonating the tenant, which is
    how a tenant's logo ended up on the platform's row.
    """
    assert_enabled()
    assert_may_manage_branding(admin)
    target = owner if owner is not None else admin
    _refuse_platform_row(
        target,
        setting=any(
            v is not None and v.strip()
            for v in (brand_name, support_email, support_whatsapp, brand_color, admin_color,
                      company_legal_name, company_address,
                      website_headline, website_subheadline, website_about, website_template)
        ) or bool(website_enabled) or bool(website_reshuffle),
    )

    # Empty string clears; None (field absent) leaves the value alone.
    if brand_name is not None:
        target.brand_name = brand_name.strip() or None
    if support_email is not None:
        target.support_email = support_email.strip() or None
    if support_whatsapp is not None:
        target.support_whatsapp = support_whatsapp.strip() or None
    if brand_color is not None:
        target.brand_color = normalize_brand_color(brand_color)
    if admin_color is not None:
        target.admin_color = normalize_brand_color(admin_color)
    if website_enabled is not None:
        target.website_enabled = bool(website_enabled)
    if company_legal_name is not None:
        target.company_legal_name = company_legal_name.strip()[:200] or None
    if company_address is not None:
        target.company_address = company_address.strip()[:1000] or None
    if website_headline is not None:
        target.website_headline = website_headline.strip()[:120] or None
    if website_subheadline is not None:
        target.website_subheadline = website_subheadline.strip()[:300] or None
    if website_about is not None:
        target.website_about = website_about.strip()[:3000] or None
    if website_template is not None:
        t = website_template.strip().lower()
        if t and t not in WEBSITE_TEMPLATES:
            raise HTTPException(status_code=400, detail=f"Website design must be one of: {', '.join(WEBSITE_TEMPLATES)}")
        target.website_template = t or None
    # Every broker's site gets its own variant number: on first switch-on, and
    # a fresh one when the platform owner asks for a new content mix.
    if website_reshuffle or (target.website_enabled and target.website_seed is None):
        target.website_seed = await next_website_seed(db)

    await db.commit()
    # With an app subdomain, the website switch decides whether the apex and
    # www are served (tenant_hosts.hostnames_for): refresh CORS, cookie scope
    # and host lookups now rather than up to a minute later.
    if website_enabled is not None:
        _tenant_hosts.invalidate()
    return to_profile(target)


async def upload_logo(
    *, admin: User, file: UploadFile, db: AsyncSession, owner: User | None = None,
) -> dict:
    """See update_branding for the admin/owner split."""
    assert_enabled()
    assert_may_manage_branding(admin)
    target = owner if owner is not None else admin
    _refuse_platform_row(target)

    raw = await file.read()
    if len(raw) > MAX_LOGO_BYTES:
        raise HTTPException(status_code=400, detail="Logo must be 2 MB or smaller")

    declared = Path(file.filename or "").suffix.lower()
    try:
        # Sniffs magic bytes and returns the canonical extension; raises if the
        # declared extension is a lie or the type is not allowed.
        ext = validate_upload(
            raw, declared, allowed_extensions=ALLOWED_EXT, label="logo",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # validate_upload returns the canonical extension including the dot.
    out_name = f"{uuid.uuid4().hex}{ext}"
    (_ensure_writable() / out_name).write_bytes(raw)

    previous = target.logo_url
    target.logo_url = f"{MEDIA_PATH_PREFIX}/{out_name}"
    await db.commit()

    # Drop the superseded file. Best-effort: a stale logo on disk is harmless,
    # a failed request because cleanup threw is not.
    if previous:
        try:
            old = Path(previous).name
            if old and old != out_name:
                (UPLOAD_DIR / old).unlink(missing_ok=True)
        except OSError as e:
            logger.warning("Could not remove superseded logo %s: %s", previous, e)

    return to_profile(target)


async def clear_logo(
    *, admin: User, db: AsyncSession, owner: User | None = None,
) -> dict:
    """Remove a row's logo. Allowed exactly where SETTING one is refused.

    `_refuse_platform_row` blocks writing a brand to the platform's own row
    because nothing can read it back — but it takes `setting=False` for this
    case on purpose, and its docstring says why: rows branded before that guard
    existed still carry a tenant's logo, and refusing every write would strand
    that data with no way to remove it from any screen.

    Nothing implemented the clear, so the stranding was real. A super-admin
    looking at the platform brand page saw some earlier tenant's mark sitting
    in the preview with an upload button that did nothing, and no way to empty
    it. `update_branding` could already clear the name and the support fields;
    this is the logo half, arriving late for the same reason the guard did.
    """
    assert_enabled()
    assert_may_manage_branding(admin)
    target = owner if owner is not None else admin
    # setting=False: a clear is permitted on every row, the platform's included.
    _refuse_platform_row(target, setting=False)

    previous = target.logo_url
    target.logo_url = None
    await db.commit()

    # Best-effort, same as the superseded-file cleanup in upload_logo: a stale
    # file on disk is harmless, a request that 500s because unlink threw is not.
    if previous:
        try:
            name = Path(previous).name
            if name:
                (UPLOAD_DIR / name).unlink(missing_ok=True)
        except OSError as e:
            logger.warning("Could not remove cleared logo %s: %s", previous, e)

    return to_profile(target)


async def update_smtp(
    *, admin: User, host: str | None, port: int | None, user: str | None,
    password: str | None, sender: str | None, tls: bool | None, db: AsyncSession,
    owner: User | None = None,
) -> dict:
    """Write a tenant's SMTP account. See update_branding for the admin/owner split.

    The refusal below is on the OWNER's role, not the caller's. It has to be: the
    caller is now always a super_admin, so testing the caller would refuse every
    request including the tenant ones this exists to serve. What is actually
    being refused is storing the PLATFORM's own SMTP in a database row — that
    belongs in the environment, where no admin screen can edit it.
    """
    assert_enabled()
    assert_may_manage_branding(admin)
    target = owner if owner is not None else admin
    if target.role == "super_admin":
        raise HTTPException(
            status_code=400,
            detail="Platform SMTP is configured through the environment, not here.",
        )

    if host is not None:
        target.smtp_host = host.strip() or None
    if port is not None:
        target.smtp_port = port or None
    if user is not None:
        target.smtp_user = user.strip() or None
    if sender is not None:
        target.smtp_from = sender.strip() or None
    if tls is not None:
        target.smtp_tls = bool(tls)
    # An absent password keeps the stored one; an empty string clears it.
    if password is not None:
        target.smtp_password = password or None

    await db.commit()
    return to_profile(target)


# ─── Referral code ───────────────────────────────────────────────────────

async def ensure_public_code(owner: User, db: AsyncSession) -> str:
    """A tenant's shareable code, minted on first use.

    Format mirrors generate_account_number() in the gateway (`PT########`) so
    the two read as a family. Retries on collision rather than trusting
    randomness — the unique index is the real guarantee, this just avoids
    surfacing an IntegrityError to the operator.
    """
    if owner.public_code:
        return owner.public_code
    for _ in range(8):
        code = f"ADM{secrets.randbelow(90000000) + 10000000}"
        clash = (await db.execute(
            select(User.id).where(User.public_code == code)
        )).scalar_one_or_none()
        if clash is None:
            owner.public_code = code
            await db.commit()
            return code
    raise HTTPException(status_code=500, detail="Could not allocate a referral code")


def referral_link(code: str) -> str:
    s = get_settings()
    base = (s.BRANDING_PUBLIC_BASE_URL or s.TRADER_APP_URL or "").rstrip("/")
    return f"{base}/auth/register?ref={code}" if base else f"/auth/register?ref={code}"


# ─── Custom domain ───────────────────────────────────────────────────────

def normalise_domain(raw: str) -> str:
    """Accept what a person actually pastes and reduce it to a bare apex.

    Operators paste 'https://Broker.com/', 'www.broker.com', 'broker.com:443'.
    Rejecting those outright is unhelpful when the intent is unambiguous.
    """
    d = (raw or "").strip().lower()
    d = re.sub(r"^[a-z]+://", "", d)      # scheme
    d = d.split("/")[0].split("?")[0]      # path / query
    d = d.split(":")[0]                    # port
    d = d.rstrip(".")                      # trailing root dot
    if d.startswith("www."):
        d = d[4:]
    if not d or not _DOMAIN_RE.match(d):
        raise HTTPException(
            status_code=400,
            detail="Enter an apex domain like broker.com — no https://, no www, no path.",
        )
    return d


def normalise_label(raw: str, *, for_admin_panel: bool = False) -> str | None:
    label = (raw or "").strip().lower().strip(".")
    if not label:
        return None
    if "." in label:
        raise HTTPException(
            status_code=400, detail="Use a single label, e.g. 'app' — not 'app.broker.com'."
        )
    if not _LABEL_RE.match(label):
        raise HTTPException(status_code=400, detail=f"'{label}' is not a valid hostname label.")
    reserved = RESERVED_LABELS - ({"admin"} if for_admin_panel else set())
    if label in reserved:
        raise HTTPException(status_code=400, detail=f"'{label}' is reserved.")
    return label


def hostnames_for(domain: str, app_subdomain: str | None,
                  admin_subdomain: str | None, website: bool = False) -> list[str]:
    """Every hostname we will answer on for this tenant.

    Delegates to packages.common so the set the CORS layer allows, the set the
    cookie scope covers, and the set the operator is told to serve all come from
    one definition. When these drifted, the symptom was a tenant reporting that
    one of their hosts 403s while another works — with nothing in any log.
    """
    return _tenant_hosts.hostnames_for(domain, app_subdomain, admin_subdomain, website)


def _resolver():
    import dns.resolver
    # configure=False ignores the container's /etc/resolv.conf. A tenant who
    # just fixed their DNS should not be told it is still wrong because a local
    # cache is holding the old answer for another hour.
    r = dns.resolver.Resolver(configure=False)
    r.nameservers = ["8.8.8.8", "1.1.1.1", "8.8.4.4", "1.0.0.1"]
    r.timeout = 5
    r.lifetime = 5
    return r


def _lookup_a(host: str) -> dict:
    import dns.resolver
    try:
        answers = _resolver().resolve(host, "A")
        return {"host": host, "ips": sorted(a.address for a in answers), "error": None}
    except dns.resolver.NXDOMAIN:
        return {"host": host, "ips": [], "error": "No DNS record exists for this host yet."}
    except dns.resolver.NoAnswer:
        return {"host": host, "ips": [], "error": "The host exists but has no A record."}
    except Exception as e:
        return {"host": host, "ips": [], "error": f"Lookup failed: {e}"}


async def check_dns(domain: str, app_subdomain: str | None,
                    admin_subdomain: str | None, website: bool = False) -> dict:
    """Resolve every hostname this tenant needs and compare against our IP."""
    ip = (get_settings().PLATFORM_PUBLIC_IP or "").strip()
    hosts = hostnames_for(domain, app_subdomain, admin_subdomain, website)
    # dnspython is blocking; four lookups at 5s each would stall the worker.
    results = await asyncio.gather(*(asyncio.to_thread(_lookup_a, h) for h in hosts))
    for r in results:
        r["matched"] = bool(ip) and ip in r["ips"]
    return {
        "platform_ip": ip,
        "records": results,
        "all_matched": bool(ip) and all(r["matched"] for r in results),
    }


def dns_instructions(domain: str, app_subdomain: str | None,
                     admin_subdomain: str | None, website: bool = False) -> list[dict]:
    """The rows a tenant copies into their registrar."""
    ip = (get_settings().PLATFORM_PUBLIC_IP or "").strip()
    rows = ([{"type": "A", "host": app_subdomain, "value": ip}]
            if app_subdomain else
            [{"type": "A", "host": "@", "value": ip},
             {"type": "A", "host": "www", "value": ip}])
    if app_subdomain and website:
        # Their website on the apex, the client area on the subdomain.
        rows += [{"type": "A", "host": "@", "value": ip},
                 {"type": "A", "host": "www", "value": ip}]
    if admin_subdomain:
        rows.append({"type": "A", "host": admin_subdomain, "value": ip})
    return rows


def domain_payload(owner: User) -> dict:
    website = bool(owner.website_enabled)
    hosts = (hostnames_for(owner.custom_domain, owner.app_subdomain, owner.admin_subdomain, website)
             if owner.custom_domain else [])
    return {
        "custom_domain": owner.custom_domain,
        "app_subdomain": owner.app_subdomain,
        "admin_subdomain": owner.admin_subdomain,
        "mode": "subdomain" if owner.app_subdomain else ("apex" if owner.custom_domain else None),
        "status": owner.custom_domain_status,
        "last_error": owner.custom_domain_last_error,
        "provisioned_at": (owner.custom_domain_provisioned_at.isoformat()
                           if owner.custom_domain_provisioned_at else None),
        "served_hostnames": hosts,
        "platform_ip": (get_settings().PLATFORM_PUBLIC_IP or "").strip(),
        "dns_records": (dns_instructions(owner.custom_domain, owner.app_subdomain,
                                         owner.admin_subdomain, website)
                        if owner.custom_domain else []),
        "app_url": (f"https://{hosts[0]}" if hosts else None),
        # Set only when the website lives on the apex apart from the client
        # area (app subdomain + website on).
        "site_url": (f"https://{owner.custom_domain}"
                     if owner.custom_domain and owner.app_subdomain and website else None),
        "admin_url": (f"https://{owner.admin_subdomain}.{owner.custom_domain}"
                      if owner.admin_subdomain and owner.custom_domain else None),
    }


async def connect_domain(
    *, admin: User, domain: str, app_subdomain: str | None,
    admin_subdomain: str | None, db: AsyncSession,
) -> dict:
    assert_enabled()
    assert_may_manage_branding(admin)

    # A super-admin holding a custom domain is always a misconfiguration, and a
    # silent one. tenant_resolver._pool_id maps a super_admin owner to the
    # PLATFORM pool — that is what a NULL assigned_admin_id means — so every
    # signup on the domain lands in the platform's own book while the tenant's
    # logo, favicon and copy render perfectly. Nothing errors, nothing logs, and
    # the tenant's Users page just stays empty. It reads as broken attribution
    # and is actually the domain sitting on the wrong row.
    #
    # The platform's own hostnames come from the environment, never from this
    # column, so there is no case where a super-admin needs one.
    if admin.role == "super_admin":
        raise HTTPException(
            status_code=400,
            detail=(
                "A custom domain belongs to a sub-admin, not to the platform "
                "owner — signups on it would land in the platform pool and the "
                "tenant's Users page would stay empty. Assign it from "
                "Sub-admins → (the tenant) → White-label domain."
            ),
        )

    if not (get_settings().PLATFORM_PUBLIC_IP or "").strip():
        raise HTTPException(
            status_code=503,
            detail="PLATFORM_PUBLIC_IP is not set on the platform, so DNS "
                   "instructions cannot be produced. Ask the platform owner.",
        )
    # Changing mode mid-flight would leave nginx serving hostnames nobody asked
    # for. Disconnect is the way to switch.
    if admin.custom_domain:
        raise HTTPException(
            status_code=400,
            detail="A domain is already connected. Disconnect it first.",
        )

    d = normalise_domain(domain)
    app_label = normalise_label(app_subdomain) if app_subdomain else None
    admin_label = (normalise_label(admin_subdomain, for_admin_panel=True)
                   if admin_subdomain else None)
    if app_label and admin_label and app_label == admin_label:
        raise HTTPException(status_code=400,
                            detail="The app and admin hosts must differ.")

    taken = (await db.execute(
        select(User.id).where(User.custom_domain == d, User.id != admin.id)
    )).scalar_one_or_none()
    if taken is not None:
        raise HTTPException(status_code=409, detail="That domain is already connected.")

    admin.custom_domain = d
    admin.app_subdomain = app_label
    admin.admin_subdomain = admin_label
    admin.custom_domain_status = STATUS_PENDING_DNS
    admin.custom_domain_last_error = None
    admin.custom_domain_provisioned_at = None
    await db.commit()

    out = domain_payload(admin)
    out["dns_check"] = await check_dns(d, app_label, admin_label, bool(admin.website_enabled))
    return out


async def verify_domain(*, admin: User, db: AsyncSession) -> dict:
    """Re-resolve. On success the domain is ready for the operator to serve.

    This does NOT issue a certificate. Every nginx block on this platform uses a
    Cloudflare Origin certificate covering *.tuskaex.com, which cannot cover a
    customer's own apex, and certbot is not installed. Provisioning is therefore
    an explicit operator step (deploy/scripts/connect-tenant-domain.sh) and the
    status only advances to READY once that has run.
    """
    assert_enabled()
    assert_may_manage_branding(admin)
    if not admin.custom_domain:
        raise HTTPException(status_code=400, detail="No domain connected.")

    was_live = admin.custom_domain_status == STATUS_READY
    result = await check_dns(admin.custom_domain, admin.app_subdomain, admin.admin_subdomain,
                             bool(admin.website_enabled))
    if result["all_matched"]:
        # READY is further along than DNS_VERIFIED; a passing re-check is no
        # reason to walk a live domain backwards.
        if not was_live:
            admin.custom_domain_status = STATUS_DNS_VERIFIED
        admin.custom_domain_last_error = None
    else:
        bad = [r for r in result["records"] if not r["matched"]]
        detail = "; ".join(
            f"{r['host']}: {r['error'] or ('points to ' + ', '.join(r['ips']) if r['ips'] else 'no A record')}"
            for r in bad
        )
        if was_live:
            # NEVER downgrade a domain we are already serving. This check
            # cannot succeed for a tenant behind Cloudflare — connect-tenant-
            # domain.sh requires the A records to be PROXIED, so they resolve
            # to Cloudflare's IPs and never to PLATFORM_PUBLIC_IP. Downgrading
            # on that basis took a working white-label site down: status left
            # READY means find_by_domain stops matching, the branding API
            # returns nulls, and the tenant's logo and favicon vanish while
            # the site keeps serving. Record what the lookup saw and leave the
            # status alone.
            admin.custom_domain_last_error = (
                f"{detail} — status left READY because the site is already being "
                f"served. A proxied (orange-cloud) Cloudflare record resolves to "
                f"Cloudflare, not to this platform's IP, so this check cannot pass "
                f"for that setup."
            )
        else:
            admin.custom_domain_status = STATUS_PENDING_DNS
            admin.custom_domain_last_error = detail
    await db.commit()

    out = domain_payload(admin)
    out["dns_check"] = result
    return out


async def mark_provisioned(*, admin: User, db: AsyncSession, ok: bool,
                           error: str | None = None) -> dict:
    """Flip to READY (or FAILED) once the operator has served the hostnames.

    Separate from verify_domain because DNS pointing at us and nginx actually
    answering on TLS are two different facts, and a tenant should not be told
    their site is live because a DNS record resolved.
    """
    assert_enabled()
    if not admin.custom_domain:
        raise HTTPException(status_code=400, detail="No domain connected.")
    if ok:
        admin.custom_domain_status = STATUS_READY
        admin.custom_domain_last_error = None
        admin.custom_domain_provisioned_at = datetime.now(timezone.utc)
    else:
        admin.custom_domain_status = STATUS_FAILED
        admin.custom_domain_last_error = error or "Provisioning failed."
    await db.commit()
    # The tenant-host snapshot drives CORS and cookie scope. Without this the
    # operator marks a domain live and it keeps being refused for up to the
    # cache TTL — which reads exactly like the provisioning step not working.
    _tenant_hosts.invalidate()
    return domain_payload(admin)


async def disconnect_domain(*, admin: User, db: AsyncSession) -> dict:
    assert_enabled()
    assert_may_manage_branding(admin)
    admin.custom_domain = None
    admin.app_subdomain = None
    admin.admin_subdomain = None
    admin.custom_domain_status = None
    admin.custom_domain_last_error = None
    admin.custom_domain_provisioned_at = None
    await db.commit()
    # Drop the host from the snapshot now rather than leaving a disconnected
    # domain able to pass CORS and capture signups for another minute.
    _tenant_hosts.invalidate()
    return domain_payload(admin)


# ─── Public lookup (unauthenticated) ─────────────────────────────────────

async def find_by_code(code: str, db: AsyncSession) -> User | None:
    if not code:
        return None
    return (await db.execute(
        select(User).where(User.public_code == code.strip().upper())
    )).scalar_one_or_none()


async def find_by_domain(host: str, db: AsyncSession) -> User | None:
    """Resolve a request Host to the tenant that owns it.

    Only READY domains match. A tenant that has connected a domain but whose
    hostnames we are not serving yet must not start capturing signups — the
    visitor would be looking at the platform's own site.
    """
    h = (host or "").strip().lower().split(":")[0]
    if not h:
        return None
    candidates = {h}
    if h.startswith("www."):
        candidates.add(h[4:])
    parts = h.split(".")
    if len(parts) > 2:
        candidates.add(".".join(parts[1:]))   # app.broker.com -> broker.com

    rows = (await db.execute(
        select(User).where(
            User.custom_domain.in_(candidates),
            User.custom_domain_status == STATUS_READY,
            User.status == "active",
        )
    )).scalars().all()
    for row in rows:
        if h in hostnames_for(row.custom_domain, row.app_subdomain, row.admin_subdomain,
                              bool(row.website_enabled)):
            return row
    return None


# ─── Media ───────────────────────────────────────────────────────────────

def serve_logo(filename: str) -> FileResponse:
    # Not gated by BRANDING_ENABLED: a logo already handed to a browser should
    # keep loading if the flag is toggled off mid-session.
    name = Path(filename or "").name
    if not name or name != filename or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    try:
        path = safe_join_under_base(UPLOAD_DIR, name)
    except PathTraversalError:
        raise HTTPException(status_code=400, detail="Invalid filename")
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path)
