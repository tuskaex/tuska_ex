from functools import lru_cache

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    ENVIRONMENT: str = "development"
    DATABASE_URL: str = "postgresql+asyncpg://tuskaex:tuskaex_dev@localhost:5432/tuskaex"
    TIMESCALE_URL: str = "postgresql+asyncpg://tuskaex:tuskaex_dev@localhost:5433/marketdata"
    REDIS_URL: str = "redis://localhost:6379/0"
    # KAFKA_BOOTSTRAP_SERVERS retained as a settings field for now so any
    # downstream IaC / .env that still defines it doesn't fail validation
    # — but Kafka itself has been removed from the stack. The kafka_client
    # module is a no-op shim.
    KAFKA_BOOTSTRAP_SERVERS: str = ""

    JWT_SECRET: str = "dev-secret-change-in-production"
    JWT_ALGORITHM: str = "HS256"
    # Short-lived access JWT (browser cookie + optional JSON for legacy clients).
    JWT_ACCESS_EXPIRY_MINUTES: int = Field(
        default=45,
        validation_alias=AliasChoices("JWT_ACCESS_EXPIRY_MINUTES", "JWT_EXPIRY_MINUTES"),
    )
    # Refresh token row expiry in DB (rotation); still enforced when validating refresh.
    JWT_REFRESH_EXPIRY_DAYS: int = 7
    # If True, both access + refresh HttpOnly cookies omit Max-Age (browser session cookies).
    # Closing the browser session clears them — user must log in again. If False, cookies use
    # Max-Age (access ~JWT_ACCESS_EXPIRY_MINUTES, refresh JWT_REFRESH_EXPIRY_DAYS) so login
    # survives browser restarts.
    JWT_REFRESH_SESSION_COOKIE: bool = True
    # Still return access_token in login/register JSON (phase out when all clients use cookies only).
    JWT_INCLUDE_LEGACY_JSON_TOKEN: bool = True

    # HttpOnly auth cookies (trader web). Secure derived from request HTTPS unless overridden.
    ACCESS_TOKEN_COOKIE_NAME: str = "pt_access"
    REFRESH_TOKEN_COOKIE_NAME: str = "pt_refresh"
    COOKIE_SAMESITE: str = "strict"  # lax | strict | none
    # If None, Secure flag follows the incoming request (HTTPS / X-Forwarded-Proto).
    COOKIE_SECURE: bool | None = None
    # Cookie Domain attribute. Set to a parent domain (e.g. ".tuskaex.com") to share
    # the auth session across the apex and subdomains (trade.*, etc.). Leave empty to
    # let the browser set a host-only cookie (works for single-host dev/local setups).
    COOKIE_DOMAIN: str = ""
    # Additional parent domains the session may be issued on, comma-separated
    # (e.g. ".tuskaex.com,.speedtrade.tech"). The trading terminal lives on a
    # DIFFERENT registrable domain from the CRM, and a cookie scoped to
    # .tuskaex.com is never sent to speedtrade.tech — the browser will not do it,
    # no matter what CORS says. So the domain attribute has to be chosen from the
    # host that is actually being served: a request arriving at
    # trade.speedtrade.tech gets Domain=.speedtrade.tech, one at trade.tuskaex.com
    # gets Domain=.tuskaex.com.
    #
    # This is only reachable through the /auth/handoff redeem flow — a user cannot
    # log in directly on the terminal domain — so widening this list does not widen
    # where passwords are accepted. Entries are matched as suffixes of the request
    # Host, longest first, and anything not matching falls back to COOKIE_DOMAIN.
    # Leave empty to keep the old single-domain behaviour exactly as it was.
    COOKIE_DOMAINS: str = ""

    # Public origin of the external trading terminal (no trailing slash), e.g.
    # "https://trade.speedtrade.tech". When set, the CRM stops rendering the
    # terminal itself and hands users off to this origin. Empty = terminal stays
    # in-app on the CRM domain (the pre-split behaviour).
    TERMINAL_APP_URL: str = ""
    # Lifetime of a single-use auth handoff code. Deliberately short: the code
    # travels in a URL, so it is exposed to history and Referer for as long as it
    # is valid. 60s is enough for a cross-domain redirect on a slow connection and
    # far too little for a stolen URL to be useful.
    HANDOFF_TTL_SECONDS: int = 60

    # Google OAuth (Sign in / Sign up with Google). Verifies id_token audience offline
    # against Google's JWKS — no client secret stored on our infra. When empty, the
    # /auth/google endpoint returns 503 and the frontend hides the button.
    GOOGLE_CLIENT_ID: str = ""

    ADMIN_JWT_SECRET: str = "admin-secret-change-in-production"
    ADMIN_JWT_ALGORITHM: str = "HS256"
    ADMIN_JWT_EXPIRY_HOURS: int = 8

    ADMIN_EMAIL: str = "admin@tuskaex.com"
    # Initial seed password for the super-admin row created by the
    # `migrate` profile. Empty by default so prod operators are forced
    # to set a strong value in their .env before the first migration —
    # see `_assert_production_secrets` below.
    ADMIN_PASSWORD: str = ""
    USER_JWT_SECRET: str = "dev-secret-change-in-production"
    USER_JWT_ALGORITHM: str = "HS256"

    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:3001"
    CORS_ALLOW_METHODS: str = "GET,POST,PUT,PATCH,DELETE,OPTIONS"
    CORS_ALLOW_HEADERS: str = "Authorization,Content-Type,X-Requested-With,Accept,X-Api-Key,X-Api-Secret"

    # Public trader app URL (password reset links). No trailing slash.
    TRADER_APP_URL: str = "http://localhost:3000"

    # Optional SMTP — required for password-reset emails in non-dev. If SMTP_HOST is empty, reset links are only logged in development.
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = ""
    SMTP_USE_TLS: bool = True

    # Market data provider (Infoway.io) — fallback when Corecen LP not configured
    INFOWAY_API_KEY: str = ""
    INFOWAY_API_URL: str = "https://api.infoway.io"

    # Admin → Indicators converts pasted Pine Script / MQL with Claude.
    # Empty disables conversion; everything else in the admin API still runs.
    ANTHROPIC_API_KEY: str = ""

    # When True, order fills and closes re-derive the user's bid/ask from the
    # broadcast MID using the user's resolved spread config (per-user / per-tier),
    # instead of trusting the single global broadcast spread — so the admin
    # spread is crossed exactly once per round trip at the USER's own rate.
    # Default OFF: this changes realized P&L for tiered accounts, so enable it
    # only after verifying on a demo account. (Floating-P&L display and the
    # SL/TP engine still use the global broadcast quote — identical for
    # non-tiered accounts; full per-account floating valuation is a follow-up.)
    USER_SPREAD_AT_EXECUTION: bool = False

    # Corecen LP (primary market data source). When CORECEN_LP_ENABLED=true the
    # market-data service stops running its own Infoway / simulator feed and
    # consumes ticks pushed from Corecen via POST /api/lp/prices/batch (HMAC).
    CORECEN_LP_ENABLED: bool = False
    # HMAC credentials — must match TUSKAEX_API_KEY / TUSKAEX_API_SECRET in the Corecen .env.
    CORECEN_LP_API_KEY: str = ""
    CORECEN_LP_API_SECRET: str = ""
    # Reject pushes older than this many ms (same tolerance as Corecen's HMAC middleware).
    CORECEN_LP_TIMESTAMP_TOLERANCE_MS: int = 60_000

    # PrimeXM XCore pricing over FIX 4.4. When enabled (and Corecen LP is not),
    # market-data streams quotes from this session instead of Infoway. Values
    # come from the "Pricing" block of PrimeXM's connection JSON. Live crypto
    # beyond BTC still comes from Binance alongside it.
    PRIMEXM_PRICING_ENABLED: bool = False
    PRIMEXM_PRICING_HOST: str = ""            # SocketConnectHost
    PRIMEXM_PRICING_PORT: int = 0             # SocketConnectPort
    PRIMEXM_PRICING_SENDER_COMP_ID: str = ""  # SenderCompID
    PRIMEXM_PRICING_TARGET_COMP_ID: str = ""  # TargetCompID
    PRIMEXM_PRICING_USERNAME: str = ""        # LoginUsername
    PRIMEXM_PRICING_PASSWORD: str = ""        # LoginPassword
    PRIMEXM_PRICING_SSL: bool = False         # SocketUseSSL
    PRIMEXM_HEARTBEAT_SEC: int = 30
    # Extra PrimeXM-name → platform-symbol pairs, e.g. "XNG/USD=NGAS,DE30=GER40".
    PRIMEXM_SYMBOL_ALIASES: str = ""

    # A-book order routing to PrimeXM (true STP) through TuskaEx's own PrimeXM
    # hub instance (trading login T030) — see packages/common/src/lp_router.py.
    LP_ROUTING_ENABLED: bool = False
    LP_ROUTER_URL: str = "http://host.docker.internal:9311"
    LP_ROUTER_TOKEN: str = ""
    LP_ROUTING_TIMEOUT_SEC: int = 10
    # Fernet key that encrypts LP connection passwords in lp_connections
    # (admin panel → LP Connection). Generate: Fernet.generate_key().
    LP_SECRETS_KEY: str = ""
    # Where market-data asks which LP is active (its pricing session follows
    # Admin → LP Connection): the gateway, on the Docker network.
    LP_CONFIG_BASE_URL: str = "http://gateway:8000"

    # PrimeXM trading session (the "Trading" block of the same JSON), held by
    # the lp-bridge service. It logs on and stays connected; it sends no orders.
    PRIMEXM_TRADING_ENABLED: bool = False
    PRIMEXM_TRADING_HOST: str = ""
    PRIMEXM_TRADING_PORT: int = 0
    PRIMEXM_TRADING_SENDER_COMP_ID: str = ""
    PRIMEXM_TRADING_TARGET_COMP_ID: str = ""
    PRIMEXM_TRADING_USERNAME: str = ""
    PRIMEXM_TRADING_PASSWORD: str = ""
    PRIMEXM_TRADING_SSL: bool = True          # SocketUseSSL (Y on PrimeXM trading)
    # XCore account name (tag 1). When set, lp-bridge asks for a balance /
    # position snapshot after each logon so the log shows the account state.
    PRIMEXM_TRADING_ACCOUNT: str = ""

    # Corecen Broker API (A-Book trade forwarding). When an A-Book user opens/closes
    # a position, TuskaEx pushes the trade to Corecen's broker API for LP routing.
    # These credentials are the API key/secret registered in Corecen's admin panel
    # for the TuskaEx broker account.
    CORECEN_BROKER_API_URL: str = ""       # e.g. https://api.corecen.com
    CORECEN_BROKER_API_KEY: str = ""       # ck_... from Corecen broker API keys
    CORECEN_BROKER_API_SECRET: str = ""    # cs_... from Corecen broker API keys

    MARGIN_CALL_LEVEL: float = 80.0
    STOP_OUT_LEVEL: float = 50.0
    MAX_OPEN_TRADES: int = 200
    DEFAULT_LEVERAGE: int = 100

    # Sentry error tracking (leave empty to disable)
    SENTRY_DSN: str = ""
    SENTRY_TRACES_SAMPLE_RATE: float = 0.1

    # Rate limiting DISABLED — add_middleware_stack skips the SlowAPI limiter
    # by default and rate_limit_http() in auth_service is now a no-op. These
    # values are kept only so env parsing doesn't break if they're set.
    RATE_LIMIT_DEFAULT: str = "1000000/minute"
    RATE_LIMIT_AUTH: str = "1000000/minute"
    RATE_LIMIT_TRADING: str = "1000000/minute"

    # Request body size limit (bytes) — 10 MB default
    MAX_REQUEST_SIZE: int = 10 * 1024 * 1024

    # OxaPay crypto payment gateway (legacy — kept mounted for in-flight + historical deposits)
    OXAPAY_MERCHANT_KEY: str = ""
    OXAPAY_SANDBOX: bool = False
    OXAPAY_CALLBACK_BASE_URL: str = ""  # public gateway URL for webhooks, e.g. "https://api.yourdomain.com"

    # Razorpay payment gateway (current default for new automated deposits).
    # User enters a USD amount; we convert USD→INR at USD_TO_INR_RATE and
    # charge INR via Razorpay Checkout. On success we credit the USD amount
    # to the user's main wallet. No `razorpay` pip SDK — httpx + stdlib hmac.
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""
    RAZORPAY_WEBHOOK_SECRET: str = ""
    # USD→INR conversion rate used to compute the INR charge amount. Configure
    # to a realistic live rate before going to production.
    USD_TO_INR_RATE: float = 83.0

    # Decentralized USDT deposit flow — per-chain explorer + RPC config.
    # All optional: with no keys the chain_verifier_engine falls back to
    # public free endpoints (rate-limited but functional for low traffic).
    ETHERSCAN_API_KEY: str = ""        # https://etherscan.io/myapikey
    BSCSCAN_API_KEY: str = ""          # https://bscscan.com/myapikey (same key works for mainnet + testnet)
    TRONGRID_API_KEY: str = ""         # https://www.trongrid.io
    ALCHEMY_API_URL: str = ""          # full URL incl key, e.g. https://eth-mainnet.g.alchemy.com/v2/<KEY>
    BSC_RPC_URL: str = ""              # public default fallback used if blank
    # BSC testnet RPC for the TuskaExVaultV1 testnet deploy. Falls back
    # to the public binance.org seed if blank. Used by the bscscan vault
    # event verifier to fetch eth_blockNumber for confirmations.
    BSC_TESTNET_RPC_URL: str = ""
    TRON_API_URL: str = "https://api.trongrid.io"

    # Absolute path recommended in production (writable volume). Relative paths are resolved from gateway CWD.
    KYC_UPLOAD_ROOT: str = "uploads/kyc"
    # Deposit proof screenshots + user payout QR for manual withdrawals (gateway). Mount same path in admin for review.
    WALLET_UPLOAD_ROOT: str = "uploads/wallet"

    # White-label branding. When False every /branding route answers 503, no
    # tenant logo or brand name is read anywhere, and outbound mail always uses
    # the platform SMTP account — i.e. the feature is completely inert.
    #
    # Default OFF because turning it on changes who transactional email comes
    # from: a client belonging to a tenant that has not configured SMTP stops
    # receiving mail entirely rather than getting it from the platform address.
    # That is the intended behaviour (a broker's mail must never leave another
    # broker's address) but it is a visible change, so it is opt-in.
    BRANDING_ENABLED: bool = False
    # Email to white-label sub-brokers and their clients. OFF: nothing is sent to
    # a broker or to anyone in a broker's pool, from any account — no OTP, no
    # welcome, no deposit/KYC/statement mail (smtp_mail.send_email skips them),
    # and a sign-up on a broker's site is created already verified because no
    # code can be mailed. Turned off by the owner on 2026-10-21; set true to
    # bring tenant mail back.
    TENANT_EMAIL_ENABLED: bool = False
    # Tenant logos. Served through a media route, never as static files.
    BRANDING_UPLOAD_DIR: str = "uploads/branding"
    # The A-record target a tenant points their domain at. Shown verbatim in the
    # DNS instructions and compared against what actually resolves, so a wrong
    # value here means every verification fails with a confusing message.
    # Empty disables the custom-domain section entirely.
    PLATFORM_PUBLIC_IP: str = ""
    # Where a branded referral link points, e.g. https://tuskaex.com. Falls back
    # to TRADER_APP_URL, which is what the IB link builder already uses.
    BRANDING_PUBLIC_BASE_URL: str = ""

    class Config:
        env_file = ".env"
        # The root .env legitimately carries vars for other consumers
        # (docker compose, backup scripts, Next.js build args). Unknown
        # keys must never crash service boot with extra_forbidden.
        extra = "ignore"


_DEFAULT_JWT_SECRETS = {
    "dev-secret-change-in-production",
    "admin-secret-change-in-production",
    "change-me",
    # .env.example placeholders — long enough to pass the >=32-char length
    # check, so they MUST be blocklisted explicitly or a copy-pasted env
    # file boots production with publicly-known signing keys.
    "CHANGE_THIS_RANDOM_64_CHAR_STRING",
    "CHANGE_THIS_OTHER_RANDOM_64_CHAR_STRING",
    "",
}

_KNOWN_WEAK_ADMIN_PASSWORDS = {
    # Every value that has ever shipped in .env.example as a default.
    # Any deployment running with one of these is effectively unpassworded —
    # an attacker who knows the project can guess it on day one. Keep ALL
    # historical values forever; never delete, only append.
    "TuskaExAdmin2026!",  # current .env.example default
    "TuskaExAdmin2025!",  # earlier TuskaEx-era default
    "NovaFxAdmin2026!",       # NovaFX-era default
    "NovaFXAdmin2025!",       # earlier NovaFX-era default
    "FXArthaAdmin2025!",      # pre-rebrand default
    "admin",
    "password",
    "changeme",
    "",
}


def _assert_production_secrets(s: Settings) -> None:
    """Refuse to start in production with default secrets baked into the
    binary. Missing/default JWT secrets let an attacker mint valid tokens;
    a default admin password is functionally an open super-admin login —
    both are the codebase's #1 security risks if the env file is ever
    forgotten. Fail loudly at process boot rather than silently
    authenticating forged or default-credential sessions."""
    if s.ENVIRONMENT.lower() != "production":
        # Dev hygiene: warn but don't refuse to boot — local devs need
        # the convenience of running with no env file at all.
        import logging
        log = logging.getLogger("tuskaex.config")
        weak_jwt = [
            n for n in ("JWT_SECRET", "ADMIN_JWT_SECRET", "USER_JWT_SECRET")
            if getattr(s, n, "") in _DEFAULT_JWT_SECRETS
        ]
        if weak_jwt:
            log.warning(
                "Using DEFAULT dev JWT secrets for: %s. Acceptable for local "
                "development only; production deploys MUST set strong values.",
                ", ".join(weak_jwt),
            )
        if s.ADMIN_PASSWORD in _KNOWN_WEAK_ADMIN_PASSWORDS:
            log.warning(
                "ADMIN_PASSWORD is empty or a known-weak default. Acceptable "
                "for local dev; production deploys MUST set a strong password "
                "(e.g. `openssl rand -base64 24`)."
            )
        return
    bad: list[str] = []
    for name in ("JWT_SECRET", "ADMIN_JWT_SECRET", "USER_JWT_SECRET"):
        val = getattr(s, name, "")
        if val in _DEFAULT_JWT_SECRETS or len(val) < 32:
            bad.append(name)
    if s.ADMIN_PASSWORD in _KNOWN_WEAK_ADMIN_PASSWORDS:
        bad.append("ADMIN_PASSWORD")
    if bad:
        raise RuntimeError(
            "Refusing to start: ENVIRONMENT=production but the following "
            "secrets are missing, default, or known-weak: "
            + ", ".join(bad)
            + ". Generate strong JWT secrets with `openssl rand -hex 32` and "
            "a strong ADMIN_PASSWORD with `openssl rand -base64 24`, then "
            "set them in /opt/tuskaex/.env before deploying."
        )


@lru_cache()
def get_settings() -> Settings:
    s = Settings()
    _assert_production_secrets(s)
    return s
