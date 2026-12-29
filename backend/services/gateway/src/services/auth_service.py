"""Auth Service — Registration, login, token management, demo user, 2FA, password reset."""
import json
import logging
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Optional

import pyotp
from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from uuid import UUID

from packages.common.src.config import get_settings
from packages.common.src.models import (
    User, UserSession, TradingAccount, AccountGroup,
    IBProfile, Referral, PasswordResetToken, UserRefreshToken, UserAuditLog,
)
from packages.common.src.schemas import TokenResponse
from packages.common.src.auth import (
    hash_password, verify_password, create_access_token,
    hash_token, decode_token,
)

logger = logging.getLogger("auth_service")

DEMO_SHARED_EMAIL = "demo@tuskaex.com"
DEMO_STARTING_BALANCE = Decimal("10000")

# Roles that belong to the admin portal and must never hold a trader session.
# Was repeated as a literal in four places (login, Google OAuth, refresh, and the
# onboarding-completeness check); adding 'sub_admin' to three of four would have
# left one door open, so it is defined once here.
STAFF_ROLES = ("admin", "super_admin", "employee", "manager", "support", "sub_admin", "tenant_staff")

_rate_buckets: dict[str, list[float]] = {}


# ─── Exceptions ───────────────────────────────────────────────────────────

class AuthServiceError(Exception):
    def __init__(self, detail: str, status_code: int = 400):
        self.detail = detail
        self.status_code = status_code
        super().__init__(detail)


def _allowed_origins() -> set[str]:
    raw = (get_settings().CORS_ORIGINS or "").split(",")
    return {o.strip().rstrip("/") for o in raw if o.strip()}


def assert_same_origin(request: Request) -> None:
    """Reject state-changing auth requests whose Origin/Referer is not on our allow-list.

    Defense in depth on top of CORS + SameSite=strict cookies. Browsers always
    send Origin on cross-origin POSTs; if it's missing entirely (e.g. curl from
    a script), we allow the call — the attacker would still need a valid id_token
    for our audience, which they cannot mint."""
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    referer = (request.headers.get("referer") or "").strip()
    if not origin and not referer:
        return  # non-browser caller; id_token audience check still gates auth

    # A request whose Origin IS the host we are serving is same-origin by
    # definition, which is the only thing this function set out to prove.
    #
    # White-label tenants make this the common case: their domains are added by
    # customers long after CORS_ORIGINS is written, so every one of them was
    # rejected with 403 on login — correct password, "Origin not allowed", and
    # no way to fix it but redeploying the env for each new customer. Comparing
    # against the served host covers every tenant, present and future, without
    # widening anything: the attacker's page is on the attacker's origin, which
    # by definition is not the host we are answering as.
    if origin:
        try:
            from urllib.parse import urlsplit
            if (urlsplit(origin).hostname or "").lower() == _served_host(request):
                return
        except ValueError:
            pass

    allowed = _allowed_origins()
    if not allowed:
        return  # not configured — trust CORS layer
    if origin and origin in allowed:
        return
    if referer:
        # match referer prefix against any allowed origin
        for ao in allowed:
            if referer.startswith(ao + "/") or referer == ao:
                return
    raise AuthServiceError("Origin not allowed", 403)


# Rate-limit helpers were lifted into packages/common so the admin API
# can share them. Re-exported here for back-compat with the existing
# `from .auth_service import rate_limit_http` callers across the gateway.
from packages.common.src.rate_limit import (  # noqa: F401  (re-export)
    client_ip_for_inet,
    rate_limit_http,
)


# ─── Utility: cookies ────────────────────────────────────────────────────

def _request_appears_secure(request: Request) -> bool:
    if request.headers.get("x-forwarded-proto", "").lower().startswith("https"):
        return True
    return request.url.scheme == "https"


def _cookie_secure_flag(request: Request) -> bool:
    st = get_settings()
    if st.COOKIE_SECURE is not None:
        return st.COOKIE_SECURE
    return _request_appears_secure(request)


def _cookie_samesite() -> str:
    v = get_settings().COOKIE_SAMESITE.lower().strip()
    if v not in ("lax", "strict", "none"):
        return "strict"
    return v


def _served_host(request: Request) -> str:
    """Public hostname the BROWSER used, lowercased, no port.

    Host alone is wrong here. Trader traffic reaches this service through the
    Next.js proxy route, which re-issues the request with fetch() — that sets
    Host to the internal `gateway:8000`, erasing the public name entirely. So:

      1. X-Forwarded-Host — set by the Next proxy (and by nginx) from the name
         the browser actually asked for. The reliable source.
      2. Origin — a fallback for callers that skip the proxy and talk to
         api.tuskaex.com directly.
      3. Host — non-proxied/local callers.

    Values are only ever matched against the COOKIE_DOMAINS allow-list, so a
    forged header can select among domains we already issue on and nothing else.
    """
    fwd = (request.headers.get("x-forwarded-host") or "").strip()
    if fwd:
        return fwd.split(",")[0].split(":")[0].strip().lower()
    origin = (request.headers.get("origin") or "").strip()
    if origin:
        try:
            from urllib.parse import urlsplit
            host = (urlsplit(origin).hostname or "").strip().lower()
            if host:
                return host
        except ValueError:
            pass
    return (request.headers.get("host") or "").split(":")[0].strip().lower()


def _cookie_domain(request: Request | None = None) -> str | None:
    """Cookie Domain attribute for this request.

    The terminal (trade.speedtrade.tech) and the CRM (tuskaex.com) are separate
    registrable domains, so one fixed Domain cannot cover both — a
    .tuskaex.com cookie is simply never sent to speedtrade.tech. COOKIE_DOMAINS
    lists every parent domain we may issue on and the one matching the served
    host wins; longest match first so a deeper parent beats a shallower one.

    A host that matches NOTHING in COOKIE_DOMAINS gets a host-only cookie (no
    Domain attribute at all), not the COOKIE_DOMAIN fallback. That case is a
    white-label tenant serving on its own domain, and stamping .tuskaex.com on
    its cookies means the browser silently discards them: you cannot set a
    cookie for a domain you are not on. Login returned 200 and the user stayed
    signed out, with nothing in any log to say why.

    Host-only is also the correct scope for a tenant — the session belongs to
    that one hostname and has no subdomains to share with.

    When COOKIE_DOMAINS is unset entirely (local dev) the old single-domain
    behaviour is kept exactly as it was."""
    st = get_settings()
    candidates = [d.strip().lower() for d in (st.COOKIE_DOMAINS or "").split(",") if d.strip()]
    if candidates:
        host = _served_host(request) if request is not None else ""
        if host:
            for d in sorted(candidates, key=len, reverse=True):
                bare = d.lstrip(".")
                if host == bare or host.endswith("." + bare):
                    return d
            # Apex-mode tenants serve broker.com AND www.broker.com, and a user
            # who signs in on one must stay signed in on the other, so those two
            # need a shared `.broker.com` cookie.
            #
            # Widened ONLY when the bare apex is itself a host we serve. In
            # subdomain mode it is not: the tenant keeps the apex for their own
            # landing page on Vercel/Webflow, and a `.broker.com` cookie would
            # be attached to every request the browser makes to that third-party
            # host — handing our session credential to somebody else's server.
            # Subdomain mode needs no widening regardless: the terminal renders
            # in place on the same host (see terminalHandoff.shouldHandOffToTerminal)
            # and the admin panel uses a different cookie name.
            from packages.common.src import tenant_hosts as _tenant_hosts
            apex = _tenant_hosts.apex_for_host(host)
            if apex and _tenant_hosts.is_tenant_host(apex):
                return f".{apex}"
            return None  # subdomain-mode or unknown host → host-only cookie
    d = (st.COOKIE_DOMAIN or "").strip()
    return d or None


def attach_auth_cookies(
    response: JSONResponse,
    request: Request,
    *,
    access_token: str,
    access_expires_at: datetime,
    raw_refresh: str,
) -> None:
    st = get_settings()
    secure = _cookie_secure_flag(request)
    ss = _cookie_samesite()
    domain = _cookie_domain(request)
    exp = access_expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    max_age_access = max(60, int((exp - datetime.now(timezone.utc)).total_seconds()))
    max_age_refresh = max(3600, st.JWT_REFRESH_EXPIRY_DAYS * 86400)
    access_kw: dict = {
        "key": st.ACCESS_TOKEN_COOKIE_NAME,
        "value": access_token,
        "httponly": True,
        "secure": secure,
        "samesite": ss,
        "path": "/",
    }
    if domain:
        access_kw["domain"] = domain
    if not st.JWT_REFRESH_SESSION_COOKIE:
        access_kw["max_age"] = max_age_access
    response.set_cookie(**access_kw)
    refresh_kw: dict = {
        "key": st.REFRESH_TOKEN_COOKIE_NAME,
        "value": raw_refresh,
        "httponly": True,
        "secure": secure,
        "samesite": ss,
        "path": "/",
    }
    if domain:
        refresh_kw["domain"] = domain
    if not st.JWT_REFRESH_SESSION_COOKIE:
        refresh_kw["max_age"] = max_age_refresh
    response.set_cookie(**refresh_kw)


def clear_auth_cookies(response: JSONResponse, request: Request) -> None:
    st = get_settings()
    secure = _cookie_secure_flag(request)
    ss = _cookie_samesite()
    domain = _cookie_domain(request)
    delete_kw_a = dict(path="/", samesite=ss, secure=secure)
    delete_kw_r = dict(path="/", samesite=ss, secure=secure)
    if domain:
        delete_kw_a["domain"] = domain
        delete_kw_r["domain"] = domain
    response.delete_cookie(st.ACCESS_TOKEN_COOKIE_NAME, **delete_kw_a)
    response.delete_cookie(st.REFRESH_TOKEN_COOKIE_NAME, **delete_kw_r)


# ─── Utility: transactional email senders ────────────────────────────────


def _send_welcome_email(user: User, *, via_google: bool) -> None:
    """Schedule a welcome email after a successful signup. Fire-and-forget:
    SMTP latency or failure must never delay the API response or roll back
    the signup."""
    try:
        from packages.common.src.smtp_mail import (
            send_email, smtp_configured, fire_and_forget,
        )
        if not smtp_configured():
            return
        from packages.common.src.email_templates import render_welcome
        st = get_settings()
        subject, html, text = render_welcome(
            first_name=user.first_name,
            trader_app_url=st.TRADER_APP_URL or "https://trade.tuskaex.com",
            via_google=via_google,
        )
        fire_and_forget(send_email(user.email, subject, html, text=text))
    except Exception as e:
        logger.warning("welcome email scheduling failed for %s: %s", user.email, e)


async def _send_login_notification_email(
    user: User,
    request: Request,
    db: AsyncSession,
    new_session_id: UUID,
) -> None:
    """Email the user that a sign-in just happened on their account.

    Fires on every login (email/password, Google, wallet) so the account
    owner has a paper trail. Best-effort, fire-and-forget — never blocks
    the login response or rolls anything back. Skips wallet-placeholder
    addresses (@wallet.tuskaex.local) since those aren't real mailboxes;
    those users get notified once they add a real email via the profile."""
    try:
        from packages.common.src.smtp_mail import (
            send_email, smtp_configured, fire_and_forget,
        )
        if not smtp_configured() or not user.email:
            return
        # Wallet-first signups get a synthesized placeholder email; sending
        # to wallet.tuskaex.local would just bounce.
        if user.email.lower().endswith("@wallet.tuskaex.local"):
            return

        ua = (request.headers.get("user-agent") or "").strip()
        from packages.common.src.email_templates import render_new_login

        ip = client_ip_for_inet(request) or None
        when_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        st = get_settings()
        subject, html, text = render_new_login(
            first_name=user.first_name,
            ip_address=str(ip) if ip else None,
            user_agent=ua,
            location=None,
            when_utc=when_utc,
            trader_app_url=st.TRADER_APP_URL or "https://trade.tuskaex.com",
        )
        fire_and_forget(send_email(user.email, subject, html, text=text))
    except Exception as e:
        logger.debug("new-login email check failed for %s: %s", getattr(user, "email", "?"), e)


# ─── Utility: account number ─────────────────────────────────────────────

def generate_account_number() -> str:
    return f"PT{secrets.randbelow(90000000) + 10000000}"


# ─── Utility: referral attribution ───────────────────────────────────────

async def _consume_referral(db: AsyncSession, user_id: UUID, referral_code: str) -> None:
    """Attach a new user to the IB whose referral_code they used. Silent no-op if the code
    is missing, expired, or owned by an inactive IB — we don't want to block signup over it.
    On a successful link, also credits the IB referrer the signup bonus (XP/AC/PS)
    per XP_Reward_mechanism slide 4."""
    code = (referral_code or "").strip()
    if not code:
        return
    ib_q = await db.execute(
        select(IBProfile).where(IBProfile.referral_code == code, IBProfile.is_active == True)
    )
    ib_profile = ib_q.scalar_one_or_none()
    if ib_profile:
        # Never across brokers: a referral pays commission up the IB tree, so a
        # link between two pools would pay one broker's IB for another's client.
        rows = (await db.execute(
            select(User.id, User.assigned_admin_id, User.role)
            .where(User.id.in_([ib_profile.user_id, user_id]))
        )).all()
        # A tenant's sub-admin acting as IB owns the pool they recruit into.
        pools = {uid: (uid if role == "sub_admin" else owner) for uid, owner, role in rows}
        if pools.get(ib_profile.user_id) != pools.get(user_id):
            return
        db.add(Referral(referrer_id=ib_profile.user_id, referred_id=user_id, ib_profile_id=ib_profile.id))


# ─── Core: issue auth response ───────────────────────────────────────────

async def issue_auth_json_response(
    user: User,
    request: Request,
    db: AsyncSession,
    *,
    status_code: int = 200,
    user_audit_action: str | None = None,
    audit_metadata: dict | None = None,
) -> JSONResponse:
    """Create user_session + refresh row, commit, return JSON (+ HttpOnly cookies).

    All inserts (session, refresh, optional audit log) are flushed together and
    committed atomically. Any exception raised before this commit leaves the
    transaction open for the route handler to roll back."""
    token, expires = create_access_token(str(user.id), user.role)
    new_session = UserSession(
        user_id=user.id,
        token_hash=hash_token(token),
        ip_address=client_ip_for_inet(request),
        user_agent=request.headers.get("user-agent"),
        expires_at=expires,
    )
    db.add(new_session)
    st = get_settings()
    raw_refresh = secrets.token_urlsafe(48)
    ref_exp = datetime.now(timezone.utc) + timedelta(days=st.JWT_REFRESH_EXPIRY_DAYS)
    db.add(
        UserRefreshToken(
            user_id=user.id,
            token_hash=hash_token(raw_refresh),
            expires_at=ref_exp,
            revoked=False,
        )
    )
    if user_audit_action:
        ua = (request.headers.get("user-agent") or "").strip()
        # device_info is plain Text; embed structured audit metadata (e.g. Google sub/email)
        # as a JSON suffix so it's later searchable via ILIKE without a schema change.
        device_info: str | None = ua[:2048] if ua else None
        if audit_metadata:
            try:
                meta_json = json.dumps(audit_metadata, separators=(",", ":"))
            except (TypeError, ValueError):
                meta_json = ""
            if meta_json:
                marker = f" :: meta={meta_json}"
                device_info = ((device_info or "") + marker)[:4096]
            # Also emit a structured app-log line so SIEM can pick it up without
            # parsing device_info, and so we don't lose the event if the DB write fails.
            logger.info(
                "auth_audit action=%s user_id=%s meta=%s",
                user_audit_action, user.id, audit_metadata,
            )
        db.add(
            UserAuditLog(
                user_id=user.id,
                action_type=user_audit_action,
                ip_address=client_ip_for_inet(request),
                device_info=device_info,
            )
        )
    await db.commit()

    # Best-effort: notify the user by email on every successful sign-in
    # (email/password, Google, wallet). Never raises into the login path.
    # Includes the Google REGISTER path so first-time Google signups still
    # see a login record, matching the client's "every login" requirement.
    if user_audit_action in (
        "LOGIN",
        "WALLET_LOGIN",
        "OAUTH_GOOGLE_LOGIN",
        "OAUTH_GOOGLE_REGISTER",
    ):
        try:
            await _send_login_notification_email(user, request, db, new_session.id)
        except Exception:
            pass

    display_token = token if st.JWT_INCLUDE_LEGACY_JSON_TOKEN else ""
    body = TokenResponse(
        access_token=display_token,
        user_id=str(user.id),
        role=user.role,
        expires_at=expires,
    )
    resp = JSONResponse(content=body.model_dump(mode="json"), status_code=status_code)
    attach_auth_cookies(
        resp, request,
        access_token=token,
        access_expires_at=expires,
        raw_refresh=raw_refresh,
    )
    return resp


# ─── Registration ─────────────────────────────────────────────────────────

async def register_user(
    email: str,
    password: str,
    first_name: str,
    last_name: str,
    phone: str | None,
    country: str | None,
    referral_code: str | None,
    request: Request,
    db: AsyncSession,
    mark_email_verified: bool = False,
) -> JSONResponse:
    """Create the account and sign the user in.

    `mark_email_verified` is set by the no-OTP path (see
    pending_registration_service, `require_email_verification` off). With the
    verification step gone nothing else would ever set the flag, and login_user
    refuses an unverified address — so the account would register cleanly and
    then be unable to sign in. Defaults False so the OTP flow, which sets it in
    complete_pending_registration, is unaffected.
    """
    assert_same_origin(request)
    from packages.common.src.settings_store import get_bool_setting

    rate_limit_http(request, "register", 15, 3600.0)
    if await get_bool_setting("maintenance_mode", False):
        raise AuthServiceError(
            "Platform is under maintenance. Registrations are temporarily disabled.", 503
        )
    from .tenant_resolver import resolve_signup_owner as _rso
    _signup_owner, _o, _c = await _rso(referral_code=referral_code, request=request, db=db)
    if not await get_bool_setting("allow_new_registrations", True, owner_id=_signup_owner):
        raise AuthServiceError("New registrations are currently disabled", 403)

    existing = await db.execute(
        select(User).where(func.lower(User.email) == email.lower())
    )
    existing_user = existing.scalar_one_or_none()
    if existing_user is not None and existing_user.email_verified:
        raise AuthServiceError("Email already registered")

    if existing_user is not None:
        # The address belongs to an account that never completed email
        # verification. Those stubs can't log in and are hidden from the
        # admin user list, so we let a fresh signup reclaim the email:
        # overwrite the old credentials/profile in place (same row, so any
        # FK children stay valid) and re-issue the OTP via the normal auth
        # response below. This is safe because nobody ever proved ownership
        # of an unverified address.
        user = existing_user
        user.email = email
        user.password_hash = hash_password(password)
        user.first_name = first_name
        user.last_name = last_name
        user.phone = phone
        user.country = country
        user.role = "user"
        user.status = "active"
        user.kyc_status = "pending"
        if mark_email_verified:
            user.email_verified = True
            user.email_verified_at = datetime.now(timezone.utc)
        await db.flush()
    else:
        user = User(
            email=email,
            password_hash=hash_password(password),
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            country=country,
            role="user",
            status="active",
            kyc_status="pending",
            email_verified=mark_email_verified,
            email_verified_at=(
                datetime.now(timezone.utc) if mark_email_verified else None
            ),
        )
        db.add(user)
        await db.flush()

    # White-label attribution. A signup that arrived through a tenant's ?ref=
    # code, or simply on the tenant's own domain, joins that tenant's pool.
    # Anything else keeps the NULL assigned_admin_id it has always had, so the
    # platform-pool path is byte-identical to before this existed.
    from .tenant_resolver import apply_signup_owner, resolve_signup_owner

    owner_id, signup_origin, code_was_tenant = await resolve_signup_owner(
        referral_code=referral_code, request=request, db=db,
    )
    apply_signup_owner(user, owner_id, signup_origin)
    await db.flush()

    # A tenant code and an IB referral code live in different namespaces. Passing
    # a tenant's code to the IB engine would credit a commission against a broker
    # row that never referred anybody.
    if referral_code and not code_was_tenant:
        await _consume_referral(db, user.id, referral_code)

    response = await issue_auth_json_response(
        user, request, db, status_code=201, user_audit_action="REGISTER",
    )
    # Welcome email is sent later, once the user has verified their email
    # and completed their profile (handled in profile_service.update_profile).
    # Firing it here used to mean the welcome arrived before the OTP code,
    # which confused new signups.
    return response


# ─── Login ────────────────────────────────────────────────────────────────

async def login_user(
    email: str,
    password: str,
    totp_code: str | None,
    request: Request,
    db: AsyncSession,
    broker_code: str | None = None,
) -> JSONResponse:
    assert_same_origin(request)
    rate_limit_http(request, "login", 40, 60.0)
    # Case-insensitive email lookup so users who registered with mixed case can still
    # sign in. The unique index on lower(email) (migration 0018) enforces uniqueness.
    result = await db.execute(select(User).where(func.lower(User.email) == email.lower()))
    user = result.scalar_one_or_none()

    # OAuth-only accounts (Google sign-in) have no password_hash. Reject the password
    # attempt with a clear message rather than silently calling bcrypt on None.
    if user and not user.password_hash:
        raise AuthServiceError(
            "This account uses Google sign-in. Click 'Continue with Google' instead.",
            400,
        )

    if not user or not verify_password(password, user.password_hash):
        raise AuthServiceError("Invalid credentials", 401)

    if user.status == "banned":
        raise AuthServiceError("Account has been banned", 403)
    if user.status == "blocked":
        raise AuthServiceError("Account has been blocked", 403)

    # Staff accounts must log in via the admin portal — never the trader
    # frontend. Done AFTER the password check so we don't reveal which
    # emails belong to admins (no enumeration via differing error
    # responses); done BEFORE 2FA + token issuance so staff credentials
    # never mint a trader session, even if the staff user accidentally
    # submitted them to the wrong form.
    if user.role in STAFF_ROLES:
        raise AuthServiceError(
            "Staff accounts must sign in via the admin portal.", 403
        )

    # Tenant isolation. A white-label login page belongs to one broker, and only
    # that broker's clients may use it — otherwise every tenant's site doubles
    # as a login form for every other tenant's users, which both places a client
    # on a site that is not theirs and confirms to a stranger that an account
    # exists. Checked after the password so a wrong host cannot be used to probe
    # which emails are registered.
    #
    # Fails OPEN when the host belongs to no tenant: the platform's own
    # hostnames, local development, and domains that are connected but not yet
    # served all land there, and none of them should lock anyone out.
    from .tenant_resolver import assert_login_allowed_on_host

    if not await assert_login_allowed_on_host(user, request, db):
        raise AuthServiceError(
            "This account belongs to a different broker. Please sign in on your "
            "own broker's site.",
            403,
        )

    # Same isolation for the multi-broker mobile app, where the broker is
    # picked from a list instead of implied by the host. Also after the
    # password check, for the same no-probing reason.
    if broker_code is not None and not await _account_in_broker(user, broker_code, db):
        raise AuthServiceError(
            "This account is not registered with the selected broker. "
            "Please choose your own broker and try again.",
            403,
        )

    # Email-verification gate. A user who never verified the email they
    # signed up with cannot hold a trader session — this keeps login in
    # step with the admin list (which hides unverified accounts) and with
    # the register flow (which lets the same email be reclaimed). To get
    # back to the OTP screen they simply re-run signup with the same email;
    # register_user reclaims the unverified stub and issues a fresh code.
    # Demo accounts are exempt (they verify nothing and use a separate flow).
    if not getattr(user, "email_verified", False) and not getattr(user, "is_demo", False):
        raise AuthServiceError(
            "Please verify your email before logging in. Re-register with the "
            "same email to receive a fresh verification code.",
            403,
        )

    # Maintenance mode: only admin / super_admin / employee roles may log in.
    if user.role not in ("admin", "super_admin", "employee"):
        from packages.common.src.settings_store import get_bool_setting
        if await get_bool_setting("maintenance_mode", False):
            raise AuthServiceError(
                "Platform is under maintenance. Please try again later.", 503
            )

    if user.two_factor_enabled:
        secret = (user.two_factor_secret or "").strip()
        if not secret:
            raise AuthServiceError(
                "Two-factor authentication is misconfigured for this account. Contact support.", 403
            )
        if not totp_code:
            raise AuthServiceError("2FA code required")
        totp = pyotp.TOTP(secret)
        # Accept either a 6-digit TOTP from the authenticator OR a
        # one-time backup code (XXXXX-XXXXX). Backup codes are a
        # legitimate self-service recovery path so a lost phone doesn't
        # require a support-ticket account-recovery (the social-
        # engineering attack surface — audit H2).
        ok = totp.verify(totp_code)
        if not ok:
            ok = await consume_2fa_backup_code(user.id, totp_code, db)
        if not ok:
            raise AuthServiceError("Invalid 2FA code", 401)

    return await issue_auth_json_response(user, request, db, user_audit_action="LOGIN")


# ─── Demo login ───────────────────────────────────────────────────────────

async def _ensure_shared_demo_user(db: AsyncSession) -> User:
    from packages.common.src.settings_store import get_int_setting

    result = await db.execute(select(User).where(User.email == DEMO_SHARED_EMAIL))
    existing = result.scalar_one_or_none()
    if existing:
        if not existing.is_demo:
            raise AuthServiceError("This email is reserved for the platform demo account", 403)
        return existing

    # default_leverage retained for any future demo-side leverage tweak.
    await get_int_setting("default_leverage", 100)
    demo_password = secrets.token_urlsafe(32)
    user = User(
        email=DEMO_SHARED_EMAIL,
        password_hash=hash_password(demo_password),
        first_name="Demo", last_name="Trader",
        role="user", status="active", kyc_status="pending",
        is_demo=True, two_factor_enabled=False, two_factor_secret=None,
    )
    db.add(user)
    await db.flush()

    # Demo users get a demo account only — no Standard/real account is
    # provisioned. Previously we created both, which surfaced a $0 real
    # account in the picker for everyone who clicked "Try with demo".
    from packages.common.src.account_groups import default_group
    dg = await default_group(db, user.assigned_admin_id, is_demo=True, name="Demo")
    db.add(TradingAccount(
        user_id=user.id, account_group_id=dg.id if dg else None,
        account_number=generate_account_number(),
        balance=DEMO_STARTING_BALANCE, equity=DEMO_STARTING_BALANCE, free_margin=DEMO_STARTING_BALANCE,
        leverage=100, currency="USD", is_demo=True,
    ))
    await db.flush()
    return user


async def _ensure_demo_trading_account(db: AsyncSession, user: User) -> None:
    # NOTE: admin can provision multiple demo accounts for a user, so this
    # existence check MUST tolerate multiple rows — use .first(), not
    # scalar_one_or_none() which raises MultipleResultsFound on 2+ matches.
    q = await db.execute(
        select(TradingAccount.id)
        .where(TradingAccount.user_id == user.id, TradingAccount.is_demo == True)
        .limit(1)
    )
    if q.scalars().first() is not None:
        return
    from packages.common.src.account_groups import default_group
    dg = await default_group(db, user.assigned_admin_id, is_demo=True, name="Demo")
    db.add(TradingAccount(
        user_id=user.id, account_group_id=dg.id if dg else None,
        account_number=generate_account_number(),
        balance=DEMO_STARTING_BALANCE, equity=DEMO_STARTING_BALANCE, free_margin=DEMO_STARTING_BALANCE,
        leverage=100, currency="USD", is_demo=True,
    ))
    await db.flush()


async def demo_login(request: Request, db: AsyncSession) -> JSONResponse:
    rate_limit_http(request, "demo-login", 30, 60.0)
    user = await _ensure_shared_demo_user(db)
    await _ensure_demo_trading_account(db, user)
    if user.status == "banned":
        raise AuthServiceError("Account has been banned", 403)
    if user.status == "blocked":
        raise AuthServiceError("Account has been blocked", 403)
    return await issue_auth_json_response(user, request, db, user_audit_action="LOGIN")


# ─── Google OAuth ─────────────────────────────────────────────────────────

async def google_oauth(
    id_token_str: str,
    referral_code: str | None,
    request: Request,
    db: AsyncSession,
) -> JSONResponse:
    """Verify a Google id_token and sign the user in. Creates a new user, links to an
    existing email-based account, or returns the existing google-linked user."""
    assert_same_origin(request)
    rate_limit_http(request, "google-oauth", 30, 60.0)

    st = get_settings()
    if not st.GOOGLE_CLIENT_ID:
        raise AuthServiceError("Google sign-in is not configured", 503)

    # Imported lazily so the rest of auth_service does not require google-auth
    # to be installed in environments that don't enable Google sign-in.
    try:
        from google.oauth2 import id_token as google_id_token  # type: ignore
        from google.auth.transport import requests as google_requests  # type: ignore
    except ImportError:
        raise AuthServiceError("Google sign-in dependency missing on server", 503)

    try:
        claims = google_id_token.verify_oauth2_token(
            id_token_str,
            google_requests.Request(),
            audience=st.GOOGLE_CLIENT_ID,
        )
    except ValueError as e:
        # Defensive: log without echoing the raw token payload back to the client.
        logger.warning("google id_token verification failed: %s", e)
        raise AuthServiceError("Invalid Google token", 401)

    # Issuer must be Google. verify_oauth2_token already checks this in current
    # versions of google-auth, but we re-validate explicitly so the contract is
    # part of *our* code and survives library upgrades.
    if claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com"):
        raise AuthServiceError("Invalid token issuer", 401)

    # Authorized party (azp) — when set, must match our client id. Belt-and-braces
    # against a token minted for a different (sibling) client in the same project.
    azp = claims.get("azp")
    if azp and azp != st.GOOGLE_CLIENT_ID:
        raise AuthServiceError("Invalid authorized party", 401)

    if not claims.get("email_verified"):
        raise AuthServiceError("Google account email is not verified", 401)

    google_id = str(claims.get("sub") or "").strip()
    email = str(claims.get("email") or "").strip().lower()
    if not google_id or not email:
        raise AuthServiceError("Google token missing required claims", 401)

    first_name = (claims.get("given_name") or "").strip()
    last_name = (claims.get("family_name") or "").strip()

    is_new = False
    # Lookup-by-google_id first. with_for_update() takes a row lock so a racing
    # second request for the same google account can't double-insert.
    user = (
        await db.execute(
            select(User).where(User.google_id == google_id).with_for_update()
        )
    ).scalar_one_or_none()

    if user is None:
        # No google-linked row — try to link to an existing password account by email.
        # Lock the row so concurrent google logins for the same email serialize.
        user = (
            await db.execute(
                select(User).where(func.lower(User.email) == email).with_for_update()
            )
        ).scalar_one_or_none()
        if user is not None:
            # Reject linking if this email is already bound to a *different* google account.
            if user.google_id and user.google_id != google_id:
                raise AuthServiceError(
                    "Email is already linked to another Google account", 409
                )
            if not user.google_id:
                user.google_id = google_id
            # Linking proves the user controls this Google-verified
            # mailbox (we checked email_verified above), so promote
            # email_verified so the OnboardingGate stops asking them
            # for an OTP they already passed at Google.
            if not user.email_verified:
                user.email_verified = True
                user.email_verified_at = datetime.utcnow()
        else:
            user = User(
                email=email,
                password_hash=None,  # OAuth-only — no password
                google_id=google_id,
                first_name=first_name,
                last_name=last_name,
                role="user",
                status="active",
                kyc_status="pending",
                is_demo=False,
                language="en",
                theme="dark",
                # Google verifies the user's mailbox upstream and we
                # validated the email_verified claim above. Skip our
                # own OTP — it would just re-prove what Google already
                # proved, and was the cause of "verification email
                # going to Google signups" UX bug.
                email_verified=True,
                email_verified_at=datetime.utcnow(),
            )
            db.add(user)
            await db.flush()
            is_new = True

            # Same white-label attribution as the password signup paths. Without
            # it, "Continue with Google" on a tenant's own domain silently drops
            # the new client into the platform pool — the one signup route that
            # leaked, and the hardest to notice because it works perfectly.
            from .tenant_resolver import apply_signup_owner, resolve_signup_owner

            owner_id, signup_origin, code_was_tenant = await resolve_signup_owner(
                referral_code=referral_code, request=request, db=db,
            )
            apply_signup_owner(user, owner_id, signup_origin)
            await db.flush()

            if referral_code and not code_was_tenant:
                await _consume_referral(db, user.id, referral_code)

    if user.status == "banned":
        raise AuthServiceError("Account has been banned", 403)
    if user.status == "blocked":
        raise AuthServiceError("Account has been blocked", 403)

    # Same staff-only block as login_user(): if a staff user happens to
    # have the trader Google flow hit their existing email, refuse to
    # mint a trader session for them. New OAuth signups always default
    # to role="user" above, so this only fires for pre-existing staff.
    if user.role in STAFF_ROLES:
        raise AuthServiceError(
            "Staff accounts must sign in via the admin portal.", 403
        )

    # Tenant isolation — same rule as login_user(). A broker's Google button
    # must not sign in another broker's client. Passes trivially for the row
    # just created above, which was assigned to this host's tenant.
    from .tenant_resolver import assert_login_allowed_on_host

    if not await assert_login_allowed_on_host(user, request, db):
        raise AuthServiceError(
            "This account belongs to a different broker. Please sign in on your "
            "own broker's site.",
            403,
        )

    # Single commit point — issue_auth_json_response below adds session + refresh
    # rows and commits once. Any failure above raises before commit, so the
    # outer route handler's rollback restores a clean state.
    response = await issue_auth_json_response(
        user, request, db,
        status_code=201 if is_new else 200,
        user_audit_action="OAUTH_GOOGLE_REGISTER" if is_new else "OAUTH_GOOGLE_LOGIN",
        audit_metadata={"google_sub": google_id, "google_email": email},
    )
    # Welcome email only for first-time Google signups — returning users
    # logging in via Google have already received it. Google's email is
    # already verified upstream so we send the welcome at OAuth time
    # rather than waiting for profile completion; flip the flag so the
    # profile path doesn't double-send.
    if is_new:
        _send_welcome_email(user, via_google=True)
        user.welcome_email_sent = True
        await db.commit()
    return response


# ─── Token refresh ────────────────────────────────────────────────────────

async def refresh_token(request: Request, db: AsyncSession) -> JSONResponse:
    rate_limit_http(request, "auth-refresh", 60, 60.0)
    st = get_settings()
    raw = request.cookies.get(st.REFRESH_TOKEN_COOKIE_NAME)
    if not raw or not raw.strip():
        raise AuthServiceError("Not authenticated", 401)
    th = hash_token(raw.strip())
    now = datetime.now(timezone.utc)
    q = await db.execute(
        select(UserRefreshToken).where(
            UserRefreshToken.token_hash == th,
            UserRefreshToken.revoked.is_(False),
            UserRefreshToken.expires_at > now,
        )
    )
    row = q.scalar_one_or_none()
    if not row:
        raise AuthServiceError("Invalid or expired session", 401)
    user = await db.get(User, row.user_id)
    if not user or user.status in ("banned", "blocked"):
        raise AuthServiceError("Not authenticated", 401)
    # If a staff role somehow still holds a trader refresh token (e.g.
    # issued before the login-side block was added), refuse to renew it.
    # The session will die on next refresh instead of cycling forever.
    if user.role in STAFF_ROLES:
        row.revoked = True
        await db.flush()
        raise AuthServiceError("Not authenticated", 401)
    row.revoked = True
    await db.flush()
    return await issue_auth_json_response(user, request, db)


# ─── Bootstrap session ────────────────────────────────────────────────────

async def bootstrap_session(access_token: str, request: Request, db: AsyncSession) -> JSONResponse:
    rate_limit_http(request, "bootstrap-session", 30, 3600.0)
    try:
        payload = decode_token(access_token.strip())
    except Exception:
        raise AuthServiceError("Invalid token", 401)
    try:
        uid = UUID(str(payload["sub"]))
    except (KeyError, ValueError, TypeError):
        raise AuthServiceError("Invalid token", 401)
    user = await db.get(User, uid)
    if not user:
        raise AuthServiceError("Invalid token", 401)
    if user.status == "banned":
        raise AuthServiceError("Account has been banned", 403)
    if user.status == "blocked":
        raise AuthServiceError("Account has been blocked", 403)
    return await issue_auth_json_response(user, request, db)


# ─── Cross-domain terminal handoff ───────────────────────────────────────
#
# The CRM (tuskaex.com) and the trading terminal (speedtrade.tech) are separate
# registrable domains. A cookie scoped to .tuskaex.com is never sent to
# speedtrade.tech — that is a browser rule, and no amount of CORS changes it.
# So a user clicking "Trade" on the CRM cannot simply be redirected: they would
# arrive logged out.
#
# The handoff below is the bridge. The CRM asks for a single-use code, the code
# (and only the code) rides the redirect URL, and the terminal trades it for its
# own cookies on its own domain.

_HANDOFF_KEY = "auth:handoff:{code}"


def terminal_origin() -> str:
    """Public origin of the external terminal, or "" when the terminal still
    runs in-app on the CRM domain (the pre-split behaviour)."""
    return (get_settings().TERMINAL_APP_URL or "").strip().rstrip("/")


def _handoff_redis():
    """Redis db 0 — pinned to 0 regardless of which db REDIS_URL selects, the
    same convention the impersonation codes in api/auth.py already use, so a
    writer and a reader can never end up on different databases."""
    import os
    import redis.asyncio as aioredis
    url = os.getenv("REDIS_URL", "redis://redis:6379/0")
    return aioredis.from_url(url.rsplit("/", 1)[0] + "/0", decode_responses=True)


async def create_terminal_handoff(
    user_id: str, request: Request, db: AsyncSession
) -> dict:
    """Mint a single-use code the terminal domain can trade for a session.

    A fresh access token is minted and parked in Redis behind a random code; the
    caller receives the code only. Because the JWT never enters a URL it cannot
    be recovered from browser history, a Referer header, or an nginx access log
    — which is exactly the leak the admin impersonation flow was rebuilt to fix.

    No UserSession row is written here. This token is a courier: it exists only
    to be decoded once by the redeem below, which then issues the real session."""
    assert_same_origin(request)
    rate_limit_http(request, "terminal-handoff", 30, 60.0)
    try:
        uid = UUID(str(user_id))
    except (ValueError, TypeError):
        raise AuthServiceError("Invalid session", 401)
    user = await db.get(User, uid)
    if not user:
        raise AuthServiceError("Invalid session", 401)
    if user.status == "banned":
        raise AuthServiceError("Account has been banned", 403)
    if user.status == "blocked":
        raise AuthServiceError("Account has been blocked", 403)
    if user.role in STAFF_ROLES:
        raise AuthServiceError("Staff accounts cannot open the trading terminal", 403)

    ttl = max(15, int(get_settings().HANDOFF_TTL_SECONDS))
    token, _expires = create_access_token(str(user.id), user.role)
    code = secrets.token_urlsafe(32)
    payload = json.dumps(
        {"access_token": token, "user_id": str(user.id)}, separators=(",", ":")
    )

    redis = _handoff_redis()
    try:
        await redis.set(_HANDOFF_KEY.format(code=code), payload, ex=ttl)
    finally:
        try:
            await redis.aclose()
        except Exception:
            pass

    return {"code": code, "expires_in": ttl, "terminal_url": terminal_origin()}


async def redeem_terminal_handoff(
    code: str, request: Request, db: AsyncSession
) -> JSONResponse:
    """Exchange a handoff code for HttpOnly cookies on the *calling* domain.

    Deliberately not routed through bootstrap_session: that shares a
    30-per-hour-per-IP bucket with admin impersonation, and a handful of traders
    behind one office NAT opening the terminal would exhaust it within minutes.
    This path gets its own limit sized for normal trading use."""
    rate_limit_http(request, "terminal-handoff-redeem", 20, 60.0)
    code = (code or "").strip()
    if not code or not (16 <= len(code) <= 128):
        raise AuthServiceError("Invalid handoff code", 400)

    redis = _handoff_redis()
    try:
        # GETDEL is atomic, so the code is single-use in the strict sense: if a
        # URL is shared or replayed, the second caller finds nothing because the
        # legitimate page load already consumed it.
        raw = await redis.getdel(_HANDOFF_KEY.format(code=code))
    finally:
        try:
            await redis.aclose()
        except Exception:
            pass

    if not raw:
        raise AuthServiceError("Handoff code expired or already used", 404)
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        raise AuthServiceError("Corrupted handoff payload", 500)

    access_token = data.get("access_token")
    if not access_token:
        raise AuthServiceError("Handoff payload missing token", 500)
    try:
        payload = decode_token(str(access_token))
        uid = UUID(str(payload["sub"]))
    except Exception:
        raise AuthServiceError("Invalid handoff token", 401)

    user = await db.get(User, uid)
    if not user:
        raise AuthServiceError("Invalid handoff token", 401)
    # Status is re-checked here, not only at mint: an account banned during the
    # code's short life must not still be able to open a terminal session.
    if user.status == "banned":
        raise AuthServiceError("Account has been banned", 403)
    if user.status == "blocked":
        raise AuthServiceError("Account has been blocked", 403)
    if user.role in STAFF_ROLES:
        raise AuthServiceError("Staff accounts cannot open the trading terminal", 403)

    return await issue_auth_json_response(user, request, db)


# ─── Forgot / Reset password ─────────────────────────────────────────────

def _reset_link_base(request: Request) -> str:
    """Base URL for the password-reset link in the email.

    Prefer the Origin the user is actually on (forwarded by the Next proxy
    and already validated by assert_same_origin in the caller) so the link
    is ALWAYS reachable — even if TRADER_APP_URL is unset and still sitting
    on its `http://localhost:3000` default, which would otherwise ship a
    dead localhost link to real users. Only trust the Origin when it's on
    our allow-list (host-header-injection guard); otherwise fall back to the
    configured TRADER_APP_URL, then a safe production host."""
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    allowed = _allowed_origins()
    if origin.startswith("http") and (not allowed or origin in allowed):
        return origin
    cfg = (get_settings().TRADER_APP_URL or "").strip().rstrip("/")
    return cfg or "https://trade.tuskaex.com"


async def forgot_password(email: str, request: Request, db: AsyncSession) -> dict:
    assert_same_origin(request)
    rate_limit_http(request, "forgot-password", 5, 600.0)
    msg = {"message": "If an account exists for this email, you will receive password reset instructions shortly."}
    # Matched without regard to case, the way sign-in matches it: an email
    # typed as "Name@Gmail.com" must find the account stored in lower case.
    result = await db.execute(select(User).where(func.lower(User.email) == email.strip().lower()))
    user = result.scalar_one_or_none()
    if not user or user.status in ("banned", "blocked"):
        logger.info("Password reset requested for an address with no active account")
        return msg

    # Only the newest code works: asking again retires any earlier one, so a
    # user who requests twice is never left with two live codes.
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used.is_(False))
        .values(used=True)
    )

    # 6-digit numeric code — the user types it into the app's reset-password
    # screen. reset_password() verifies hash_token(code), so the same backend
    # path handles it; no magic link needed.
    raw = f"{secrets.randbelow(10**6):06d}"
    token_hash = hash_token(raw)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)
    db.add(PasswordResetToken(user_id=user.id, token_hash=token_hash, expires_at=expires_at, used=False))
    await db.commit()

    settings = get_settings()

    from packages.common.src.smtp_mail import send_password_reset_email, smtp_configured
    if smtp_configured():
        sent = await send_password_reset_email(user.email, raw)
        if sent:
            logger.info("Password reset code sent to %s", user.email)
        else:
            logger.error("Password reset email failed for %s", user.email)
    elif settings.ENVIRONMENT == "development":
        logger.warning("Password reset code (dev, SMTP not configured): %s", raw)
    else:
        logger.warning("SMTP not configured — no email sent for %s", user.email)

    return msg


async def reset_password(
    token: str, new_password: str, request: Request, db: AsyncSession, email: Optional[str] = None,
) -> dict:
    assert_same_origin(request)
    rate_limit_http(request, "reset-password", 20, 600.0)
    token_hash = hash_token(token.strip())
    now = datetime.now(timezone.utc)
    q = select(PasswordResetToken).where(
        PasswordResetToken.token_hash == token_hash,
        PasswordResetToken.used.is_(False),
        PasswordResetToken.expires_at > now,
    )
    # The web form sends the email the code was requested for, which ties
    # the 6-digit code to that one account: a guessed code can then only
    # ever unlock the account it was typed for. Older clients that send the
    # code alone are still accepted.
    if email:
        q = q.join(User, User.id == PasswordResetToken.user_id).where(
            func.lower(User.email) == email.strip().lower()
        )
    result = await db.execute(q)
    row = result.scalars().first()
    if not row:
        raise AuthServiceError("Invalid or expired reset code")
    user = await db.get(User, row.user_id)
    if not user:
        raise AuthServiceError("Invalid or expired reset code")
    user.password_hash = hash_password(new_password)
    # Every outstanding code for this account dies with the reset.
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used.is_(False))
        .values(used=True)
    )
    await db.commit()
    return {"message": "Password has been reset. You can sign in now."}


# ─── 2FA ──────────────────────────────────────────────────────────────────

async def setup_2fa(user_id: UUID, db: AsyncSession) -> dict:
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    secret = pyotp.random_base32()
    totp = pyotp.TOTP(secret)
    # Issuer is the label the authenticator app shows: the broker's name for a
    # white-label broker's client, "TuskaEx" for everyone else (unchanged).
    from packages.common.src.tenant_brand import brand_name_for
    issuer = await brand_name_for(user, db)
    provisioning_uri = totp.provisioning_uri(name=user.email, issuer_name=issuer)
    user.two_factor_secret = secret
    await db.commit()
    return {"secret": secret, "qr_uri": provisioning_uri}


async def verify_2fa(user_id: UUID, code: str, db: AsyncSession) -> dict:
    """Confirms the freshly-set TOTP secret with a real code, then mints
    eight one-time backup codes — bcrypt-hashed in the DB, returned in
    plaintext exactly once. The user's instructions tell them to print
    or save these somewhere offline; lose the phone, use a code, sign
    in. Without this path the only fallback is a support ticket which
    is the social-engineering attack surface (audit H2)."""
    from packages.common.src.models import TwoFactorBackupCode
    from sqlalchemy import delete as sql_delete

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user.two_factor_secret:
        raise AuthServiceError("2FA not set up")
    totp = pyotp.TOTP(user.two_factor_secret)
    if not totp.verify(code):
        raise AuthServiceError("Invalid code", 401)
    user.two_factor_enabled = True

    # Burn any old backup codes from a previous setup attempt before
    # issuing a fresh batch — otherwise stale codes from a previous
    # secret could still authenticate against this user.
    await db.execute(
        sql_delete(TwoFactorBackupCode).where(TwoFactorBackupCode.user_id == user_id)
    )
    plaintext_codes = []
    for _ in range(8):
        # 10 hex chars (40 bits of entropy) — formatted as XXXXX-XXXXX
        # for readability when transcribing.
        raw = secrets.token_hex(5).upper()
        formatted = f"{raw[:5]}-{raw[5:]}"
        plaintext_codes.append(formatted)
        db.add(TwoFactorBackupCode(
            user_id=user_id,
            code_hash=hash_password(formatted),
        ))
    await db.commit()
    return {
        "message": "2FA enabled successfully",
        "backup_codes": plaintext_codes,
        "backup_code_warning": (
            "Save these one-time recovery codes somewhere safe. Each "
            "code works exactly once if you lose access to your "
            "authenticator app. We will never show them again."
        ),
    }


async def consume_2fa_backup_code(user_id: UUID, code: str, db: AsyncSession) -> bool:
    """Try every active backup code; bcrypt-verify against `code`. On
    match, mark that code used (single-use) and return True. Constant-
    time-ish: we always loop the full set even on early hit so timing
    can't reveal how many codes the user has remaining."""
    from packages.common.src.models import TwoFactorBackupCode

    rows_q = await db.execute(
        select(TwoFactorBackupCode).where(
            TwoFactorBackupCode.user_id == user_id,
            TwoFactorBackupCode.used_at.is_(None),
        )
    )
    rows = rows_q.scalars().all()
    candidate = (code or "").strip().upper()
    if not candidate:
        return False
    matched: TwoFactorBackupCode | None = None
    for row in rows:
        if verify_password(candidate, row.code_hash):
            matched = row  # don't break — keep timing roughly constant
    if matched is None:
        return False
    matched.used_at = datetime.now(timezone.utc)
    await db.commit()
    return True


async def regenerate_2fa_backup_codes(user_id: UUID, db: AsyncSession) -> dict:
    """User-initiated rotation. Burns all existing codes and issues a
    fresh batch — used when the printed sheet is suspected lost."""
    from packages.common.src.models import TwoFactorBackupCode
    from sqlalchemy import delete as sql_delete

    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if not user or not user.two_factor_enabled:
        raise AuthServiceError("2FA is not enabled")

    await db.execute(
        sql_delete(TwoFactorBackupCode).where(TwoFactorBackupCode.user_id == user_id)
    )
    plaintext_codes = []
    for _ in range(8):
        raw = secrets.token_hex(5).upper()
        formatted = f"{raw[:5]}-{raw[5:]}"
        plaintext_codes.append(formatted)
        db.add(TwoFactorBackupCode(
            user_id=user_id, code_hash=hash_password(formatted),
        ))
    await db.commit()
    return {"backup_codes": plaintext_codes}


# ─── Password change ─────────────────────────────────────────────────────

async def change_password(user_id: UUID, old_password: str, new_password: str, db: AsyncSession) -> dict:
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not verify_password(old_password, user.password_hash):
        raise AuthServiceError("Current password is incorrect")
    user.password_hash = hash_password(new_password)
    await db.commit()
    return {"message": "Password changed successfully"}


# ─── Get current user profile ─────────────────────────────────────────────

async def get_me(user_id: UUID, db: AsyncSession) -> dict:
    """Return the user row plus the computed `profile_complete` flag.

    A profile is "complete" when all the fields the trader UI needs before
    deposits / trading become available are populated. Demo accounts and
    staff (admin/employee) auto-pass — they don't need to fill the gate."""
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise AuthServiceError("User not found", 404)

    if user.is_demo or user.role in STAFF_ROLES:
        complete = True
    else:
        complete = bool(
            (user.first_name or "").strip()
            and (user.last_name or "").strip()
            and (user.phone or "").strip()
            and (user.country or "").strip()
            and (user.address or "").strip()
            and (user.city or "").strip()
            and (user.state or "").strip()
            and (user.postal_code or "").strip()
            and user.date_of_birth is not None
        )

    # Onboarding gate inputs. The trader app's OnboardingGate reads these
    # to decide which steps to render (profile / connect wallet / verify
    # email). Demo and staff accounts skip the gate entirely — their
    # onboarding_complete is always True. For everyone else, ALL THREE of
    # profile_complete, wallet_linked, and email_verified must be true.
    #
    # Grandfather rule: users created before the email + wallet
    # mandate landed (commit d862363, 2026-05-08) were trading on the
    # platform under the old rules. Retroactively forcing them into
    # OTP + wallet linking traps them in a non-dismissible modal on
    # next login. They're treated as onboarded; per-action checks
    # (e.g. wallet required for withdrawal) still apply when they
    # actually try to move money.
    ONBOARDING_RULE_CUTOFF = datetime(2026, 5, 8, tzinfo=timezone.utc)
    is_wallet_placeholder = bool(
        (user.email or "").lower().endswith("@wallet.tuskaex.local")
    )
    wallet_linked = bool((user.wallet_address or "").strip())
    email_verified = bool(getattr(user, "email_verified", False))
    is_pre_policy = (
        user.created_at is not None and user.created_at < ONBOARDING_RULE_CUTOFF
    )
    # Wallet linking gate — temporarily False while the wallet feature
    # is still being completed (frontend mirror: WALLET_LINK_REQUIRED in
    # OnboardingGate.tsx, and the same flag in
    # packages/common/src/auth.require_onboarded — keep all three in sync).
    # Per-action wallet checks (e.g. wallet required for withdrawal)
    # still apply independently of this flag.
    WALLET_LINK_REQUIRED = False
    wallet_ok = wallet_linked if WALLET_LINK_REQUIRED else True
    placeholder_block = is_wallet_placeholder if WALLET_LINK_REQUIRED else False
    if (
        user.role in ("admin", "super_admin", "employee")
        or bool(user.is_demo)
        or is_pre_policy
    ):
        onboarding_complete = True
    else:
        onboarding_complete = bool(
            complete and wallet_ok and email_verified and not placeholder_block
        )

    return {
        "id": user.id,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "phone": user.phone,
        "country": user.country,
        "address": user.address,
        "city": user.city,
        "state": user.state,
        "postal_code": user.postal_code,
        "date_of_birth": user.date_of_birth,
        "role": user.role,
        "status": user.status,
        "kyc_status": user.kyc_status,
        "is_demo": bool(user.is_demo),
        "main_wallet_balance": float(user.main_wallet_balance or 0),
        "two_factor_enabled": bool(user.two_factor_enabled),
        "language": user.language or "en",
        "theme": user.theme or "dark",
        "profile_complete": complete,
        "wallet_address": user.wallet_address,
        "wallet_linked": wallet_linked,
        "email_verified": email_verified,
        "is_wallet_placeholder": is_wallet_placeholder,
        "onboarding_complete": onboarding_complete,
        "has_password": bool(user.password_hash),
        "has_google": bool(user.google_id),
        "created_at": user.created_at,
        "broker": await _broker_for(user, db),
    }


async def _account_in_broker(user: User, broker_code: str, db: AsyncSession) -> bool:
    """Does `user` belong to the broker with public code `broker_code`?

    An empty code means the platform pool (no assigned broker).
    """
    from .tenant_resolver import find_owner_by_code

    code = (broker_code or "").strip()
    if not code:
        return user.assigned_admin_id is None
    owner = await find_owner_by_code(code, db)
    if owner is None:
        return False
    if owner.role == "super_admin":
        return user.assigned_admin_id is None
    return user.assigned_admin_id == owner.id


async def _broker_for(user: User, db: AsyncSession) -> dict | None:
    """The white-label broker this user belongs to; None for the platform pool.

    Lets the multi-broker mobile app re-brand itself after sign-in.
    """
    try:
        from ..api.brokers import broker_payload, with_logo_fallback
        owner_id = user.id if user.role == "sub_admin" else user.assigned_admin_id
        if not owner_id:
            return None
        owner = (await db.execute(select(User).where(User.id == owner_id))).scalar_one_or_none()
        return await with_logo_fallback(broker_payload(owner), db)
    except Exception:
        logger.warning("broker lookup for /me failed", exc_info=True)
        return None


# ─── Logout ───────────────────────────────────────────────────────────────

async def logout_user(user_id: UUID, request: Request, db: AsyncSession) -> JSONResponse:
    ua = (request.headers.get("user-agent") or "").strip()
    db.add(UserAuditLog(
        user_id=user_id, action_type="LOGOUT",
        ip_address=client_ip_for_inet(request),
        device_info=ua[:2048] if ua else None,
    ))
    await db.execute(
        update(UserRefreshToken).where(
            UserRefreshToken.user_id == user_id,
            UserRefreshToken.revoked.is_(False),
        ).values(revoked=True)
    )
    result = await db.execute(
        select(UserSession).where(UserSession.user_id == user_id, UserSession.is_active == True)
    )
    for s in result.scalars().all():
        s.is_active = False
    await db.commit()

    resp = JSONResponse(content={"message": "Logged out"})
    clear_auth_cookies(resp, request)
    return resp
