"""Users, sessions, KYC docs, audit + IP logs, employees."""
import uuid
from datetime import datetime

from sqlalchemy import (
    Column, String, Boolean, Integer, DateTime, ForeignKey, Text, Numeric,
)
from sqlalchemy.dialects.postgresql import UUID, INET, JSONB
from sqlalchemy.orm import relationship

from ..database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String(255), unique=True, nullable=False, index=True)
    # OTP-verified email flag. Set TRUE when:
    #   • Google sign-in (Google verifies upstream — backfilled by 0041)
    #   • User completes /auth/email/verify-otp
    # Stays FALSE for password-only signups (until OTP) and for wallet-first
    # signups with the placeholder @wallet.tuskaex.local email.
    email_verified = Column(Boolean, nullable=False, default=False, server_default="false")
    email_verified_at = Column(DateTime(timezone=True), nullable=True)
    # Flips True the first time profile completion finishes successfully so
    # the welcome email never gets re-sent on later profile edits.
    welcome_email_sent = Column(Boolean, nullable=False, default=False, server_default="false")
    phone = Column(String(20))
    password_hash = Column(String(255), nullable=True)  # nullable for OAuth-only users
    google_id = Column(String(64), nullable=True, index=True)  # Google `sub` claim if signed in via Google
    first_name = Column(String(100))
    last_name = Column(String(100))
    date_of_birth = Column(DateTime)
    country = Column(String(100))
    address = Column(Text)
    city = Column(String(100))
    state = Column(String(100))
    postal_code = Column(String(20))
    # Profile avatar — JSON string for a preset avatar, or a data-URI / URL for
    # a user photo. Null = use the default app avatar.
    avatar = Column(Text, nullable=True)
    role = Column(String(20), default="user")
    status = Column(String(20), default="active")
    kyc_status = Column(String(20), default="pending")
    # KYC reminder cadence stage: 0 = none sent, 1 = 3-day reminder fired,
    # 2 = 7-day reminder fired (terminal — no further reminders).
    kyc_reminder_stage = Column(Integer, default=0, server_default="0", nullable=False)
    is_demo = Column(Boolean, default=False)
    # When TRUE the trader is routed to swap-free (Islamic) account groups
    # by default and is exempt from the overnight leverage fee engine.
    is_islamic = Column(Boolean, default=False, server_default="false")
    # Set to TRUE when the user holds an active VipPass (mirrored on User
    # for fast lookup at reward-application time). Gated by
    # system_settings.vip_pass_enabled until token economics land.
    is_vip = Column(Boolean, default=False, server_default="false")
    two_factor_enabled = Column(Boolean, default=False)
    two_factor_secret = Column(String(255))
    language = Column(String(10), default="en")
    theme = Column(String(10), default="dark")
    book_type = Column(String(1), default="B", server_default="B")  # 'A' (LP routed) or 'B' (internal)
    trading_blocked_until = Column(DateTime(timezone=True))
    main_wallet_balance = Column(Numeric(18, 8), nullable=False, default=0)
    # Lowercased EVM address (0x + 40 hex). Unique via the partial index
    # ix_users_wallet_address_lower (migration 0034). Set on first SIWE
    # sign-in or after a manual link from /profile/wallet/link.
    wallet_address = Column(String(42), nullable=True)
    # Wallet metadata added by 0042. wallet_chain is the chain id slug we
    # use throughout (eth | bsc | polygon | arbitrum | tron). The two
    # timestamps capture the most recent link/disconnect actions on this
    # account; on a fresh re-link, wallet_connected_at is set and
    # wallet_disconnected_at is cleared. The forensic trail of every prior
    # disconnect lives in the wallet_cooldowns table, not here.
    wallet_chain = Column(String(20), nullable=True)
    wallet_connected_at = Column(DateTime(timezone=True), nullable=True)
    wallet_disconnected_at = Column(DateTime(timezone=True), nullable=True)

    # ── White-label tenancy (migration 0057) ──────────────────────────────
    # Which sub-admin owns this client. NULL means the platform pool, which is
    # what every pre-existing row is and what super-admin sees by default — so
    # adding this column changes nothing until a client is explicitly assigned.
    #
    # A sub-admin is a User with role='sub_admin'. Deliberately NOT role='admin':
    # require_permission() in the admin service short-circuits for 'admin' and
    # 'super_admin', so a sub-admin carrying that role would bypass every
    # permission check and see every tenant's clients.
    assigned_admin_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    # Telemetry for pool moves — who moved this client out of whichever pool it
    # was in, and when. Kept on the row rather than only in the audit log so the
    # admin UI can show it without a join.
    last_transferred_at = Column(DateTime(timezone=True), nullable=True)
    last_transferred_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    # Revenue split for a sub-admin (role='sub_admin'), 0..100. NULL on clients.

    # ── White-label branding (migration 0058) ────────────────────────────
    # Set on a sub-admin; their clients inherit it. All NULL on a client row.
    brand_name = Column(String(80), nullable=True)
    # A path into the branding media route, not a filesystem path — nothing in
    # this repo serves /uploads directly.
    logo_url = Column(Text, nullable=True)
    support_email = Column(String(255), nullable=True)
    # Public website on their domain (migration 0082): off = the domain goes
    # straight to login. The legal name and address are what the site names
    # as the operating company.
    website_enabled = Column(Boolean, nullable=False, default=False, server_default="false")
    company_legal_name = Column(String(200), nullable=True)
    company_address = Column(Text, nullable=True)
    # Their website's own copy; empty = the template's default wording.
    website_headline = Column(String(120), nullable=True)
    website_subheadline = Column(String(300), nullable=True)
    website_about = Column(Text, nullable=True)
    # Website variant number (unique per broker; picks design and copy) and an
    # optional pinned colour design (NULL = from the variant number), 0083.
    website_template = Column(String(20), nullable=True)
    website_seed = Column(Integer, nullable=True)
    support_whatsapp = Column(String(32), nullable=True)
    # Theme colour, uppercase `#RRGGBB` (migration 0062). NULL = platform blue.
    brand_color = Column(String(7), nullable=True)
    # Accent of the sub-broker's own admin panel (migration 0064). NULL falls
    # back to brand_color, then platform blue.
    admin_color = Column(String(7), nullable=True)
    # Client features switched off for this broker's clients (migration 0063),
    # e.g. {"deposits": false}. Missing key / NULL = enabled. Read by the
    # gateway (api/brokers.py) for the mobile app and for enforcement.
    client_features = Column(JSONB, nullable=True)

    # Per-tenant outbound SMTP. A tenant that has not configured this sends no
    # client email at all — deliberately, so one broker's mail never leaves
    # another broker's (or the platform's) address.
    smtp_host = Column(String(255), nullable=True)
    smtp_port = Column(Integer, nullable=True)
    smtp_user = Column(String(255), nullable=True)
    smtp_password = Column(Text, nullable=True)
    smtp_from = Column(String(255), nullable=True)
    smtp_tls = Column(Boolean, nullable=False, default=True, server_default="true")

    # ── Custom domain (migration 0059) ───────────────────────────────────
    # Public, shareable code for a tenant's referral link (?ref=ADM12345678).
    # Distinct from ib_profiles.referral_code — that belongs to the affiliate
    # tree and pays commission; this only decides which brand a visitor sees.
    public_code = Column(String(20), nullable=True)
    # Apex only — lowercase, no scheme, no www, no path.
    custom_domain = Column(String(253), nullable=True)
    # Subdomain mode: the user app lives at <app_subdomain>.<custom_domain>.
    app_subdomain = Column(String(63), nullable=True)
    # Optional admin panel host: <admin_subdomain>.<custom_domain>.
    admin_subdomain = Column(String(63), nullable=True)
    # PENDING_DNS -> DNS_VERIFIED -> PROVISIONING -> READY | FAILED.
    # A plain string, not an enum: the lifecycle is owned by branding_service
    # and adding a state should not need a migration.
    custom_domain_status = Column(String(20), nullable=True)
    custom_domain_last_error = Column(Text, nullable=True)
    custom_domain_provisioned_at = Column(DateTime(timezone=True), nullable=True)
    # How this user arrived: PLATFORM | BRANDED_REFERRAL | CUSTOM_DOMAIN.
    signup_origin = Column(String(20), nullable=True)

    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at = Column(DateTime(timezone=True), default=datetime.utcnow, onupdate=datetime.utcnow)

    accounts = relationship("TradingAccount", back_populates="user", lazy="selectin")
    sessions = relationship("UserSession", back_populates="user")
    password_reset_tokens = relationship("PasswordResetToken", back_populates="user", lazy="selectin")
    refresh_tokens = relationship("UserRefreshToken", back_populates="user", lazy="selectin")


class UserSession(Base):
    __tablename__ = "user_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    token_hash = Column(String(255), nullable=False)
    ip_address = Column(INET)
    user_agent = Column(Text)
    device_info = Column(JSONB)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    expires_at = Column(DateTime(timezone=True), nullable=False)

    user = relationship("User", back_populates="sessions")


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash = Column(String(255), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)

    user = relationship("User", back_populates="password_reset_tokens")


class SensitiveActionChallenge(Base):
    """Polymorphic step-up auth challenge.

    Powers the async multi-roundtrip flows where the user must prove
    something out-of-band before a high-risk action proceeds:
      • email_change   — OTP to OLD email or fresh SIWE signature
      • wallet_link    — (future) extra verification beyond SIWE
      • wallet_disconnect — (future) async if password verification
                            isn't available inline
      • withdrawal     — (future) async if needed for thresholds
      • password_reset — existing flow uses its own table; new flows can
                          adopt this for parity

    Inline step-up (password / fresh SIWE signature in the same request
    body) does NOT use this table — those are stateless and verified on
    the spot.

    `challenge_data` is JSONB holding the per-method state:
      • method='otp_old_email' → {"code_hash": "<sha256>", "target": "old@…"}
      • method='siwe'          → {"nonce": "<hex>", "address": "<0x…>"}
      • method='totp'          → {"window": 1}  (future)
      • method='passkey'       → {"challenge": "<b64>"}  (future)

    `metadata` is JSONB holding the action-specific context the action
    handler will read after `verified_at` is set:
      • action='email_change' → {"target_email": "new@example.com"}
      • action='withdrawal'   → {"amount": "50.00", "currency": "USD"}
    """
    __tablename__ = "sensitive_action_challenges"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    action = Column(String(40), nullable=False)
    method = Column(String(40), nullable=False)
    challenge_data = Column(JSONB, nullable=True)
    challenge_metadata = Column("metadata", JSONB, nullable=True)
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    consumed_at = Column(DateTime(timezone=True), nullable=True)


class EmailOtpCode(Base):
    """One-time-passcode for email verification.

    Issued by /auth/email/start-verification and consumed by
    /auth/email/verify-otp. The OTP itself is hashed with SHA-256 +
    a per-row salt so a DB read can't replay live codes. `target_email`
    is the address being verified — for the change-email flow this
    differs from users.email until the OTP succeeds, at which point
    we promote target_email → users.email and flip email_verified=true.
    """
    __tablename__ = "email_otp_codes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    target_email = Column(String(255), nullable=False)
    code_hash = Column(String(128), nullable=False)
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    created_at = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    consumed_at = Column(DateTime(timezone=True), nullable=True)


class UserRefreshToken(Base):
    __tablename__ = "user_refresh_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash = Column(String(255), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)

    user = relationship("User", back_populates="refresh_tokens")


class WalletAuthNonce(Base):
    """Single-use nonces for SIWE (EIP-4361) sign-in and account-link flows.

    A row is inserted by `wallet_auth_service.issue_nonce()` and consumed by
    a single atomic `UPDATE … RETURNING` in `verify_signature()`. After
    consume, `consumed_at` is set so a replay of the same SIWE message
    returns 401. `expires_at` (default 5 min from creation) prevents stale
    nonces from accumulating; a periodic cleanup is not strictly required.
    """
    __tablename__ = "wallet_auth_nonces"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    address = Column(String(42), nullable=False)
    nonce = Column(String(64), nullable=False, unique=True)
    chain_id = Column(Integer, nullable=False)
    issued_for = Column(String(20), nullable=False, default="login")
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    ip_address = Column(INET)
    user_agent_hash = Column(String(64))
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    consumed_at = Column(DateTime(timezone=True))


class FundMoveApproval(Base):
    """Pending admin add-fund / deduct-fund actions awaiting a SECOND
    admin's approval (2-person rule). A single compromised finance-tier
    account cannot drain the platform — moves above the configured
    threshold land here as `status='pending'` and only the executor
    flips them to `executed` after a different admin signs off."""
    __tablename__ = "fund_move_approvals"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    action = Column(String(20), nullable=False)          # 'add_fund' | 'deduct_fund'
    target_user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    target_account_id = Column(UUID(as_uuid=True))
    amount = Column(Numeric(18, 8), nullable=False)
    source = Column(String(20))
    description = Column(Text)
    requested_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    requested_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    approved_by = Column(UUID(as_uuid=True), ForeignKey("users.id"))
    approved_at = Column(DateTime(timezone=True))
    rejected_by = Column(UUID(as_uuid=True), ForeignKey("users.id"))
    rejected_at = Column(DateTime(timezone=True))
    rejection_reason = Column(Text)
    status = Column(String(20), default="pending", nullable=False)
    executed_at = Column(DateTime(timezone=True))


class TwoFactorBackupCode(Base):
    """Bcrypt-hashed one-time codes for 2FA recovery. Generated at
    setup, displayed once, then only verified-and-burned on use."""
    __tablename__ = "user_2fa_backup_codes"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    code_hash = Column(String(255), nullable=False)
    used_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)


class IdempotencyKey(Base):
    """Cache of (scope, key_hash) → cached HTTP response so a network-
    blip retry of the same request returns the same answer instead of
    creating a duplicate row."""
    __tablename__ = "idempotency_keys"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    scope = Column(String(40), nullable=False)
    key_hash = Column(String(64), nullable=False)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    response_status = Column(Integer, nullable=False)
    response_json = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)


class KYCDocument(Base):
    __tablename__ = "kyc_documents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    document_type = Column(String(30), nullable=False)
    file_url = Column(Text, nullable=False)
    status = Column(String(20), default="pending")
    rejection_reason = Column(Text)
    reviewed_by = Column(UUID(as_uuid=True), ForeignKey("users.id"))
    reviewed_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)


class IPLog(Base):
    __tablename__ = "ip_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    ip_address = Column(INET, nullable=False)
    action = Column(String(50))
    user_agent = Column(Text)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    admin_id = Column(UUID(as_uuid=True), ForeignKey("users.id"))
    action = Column(String(100), nullable=False)
    entity_type = Column(String(50))
    entity_id = Column(UUID(as_uuid=True))
    old_values = Column(JSONB)
    new_values = Column(JSONB)
    ip_address = Column(INET)
    # Whose admin panel the action happened in: the sub-broker's id for a
    # sub-broker (or their staff), NULL for the platform. Stamped by
    # write_audit_log; a sub-broker's Admin audit logs show only their own.
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)


class UserAuditLog(Base):
    """Trader-facing activity (login, logout, orders) for admin review — separate from admin AuditLog."""

    __tablename__ = "user_audit_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    action_type = Column(String(80), nullable=False)
    ip_address = Column(String(64))
    device_info = Column(Text)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)

    user = relationship("User", foreign_keys=[user_id], lazy="noload")


class Employee(Base):
    __tablename__ = "employees"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), unique=True)
    role = Column(String(30), nullable=False)
    is_active = Column(Boolean, default=True)
    extra_permissions = Column(JSONB, default=list, nullable=True)
    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)

    user = relationship("User", lazy="selectin")
