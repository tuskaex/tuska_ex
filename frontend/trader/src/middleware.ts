import { NextResponse, type NextRequest } from 'next/server';
import { isTenantBlockedPath } from '@/config/marketingPaths';
import { isTenantHost } from '@/lib/tenantHost';
import { siteNotAvailable, tenantHostInfo, tenantHostIsLive } from '@/lib/tenantLiveness';
import { SITE_PATHS } from '@/lib/siteBrand';

/**
 * ── Terminal on its own domain (NEXT_PUBLIC_TERMINAL_ORIGIN) ──────
 * The trading terminal has moved to speedtrade.tech; tuskaex.com keeps the
 * CRM (dashboard, wallet, KYC, deposits, IB, support). Those are different
 * registrable domains, so the `.tuskaex.com` session cookie cannot follow the
 * user — see `src/lib/terminalHandoff.ts` for the single-use-code bridge that
 * carries the session across. This middleware's part is small: keep
 * /trading/terminal from rendering anywhere except the terminal host, and send
 * strays to /terminal, which does the minting.
 *
 * Everything below is the older tuskaex.com-only split. It still runs when
 * NEXT_PUBLIC_TERMINAL_ORIGIN is unset (local dev, or a rollback), and is
 * bypassed for terminal paths when it is set.
 *
 * Domain split (asymmetric, by design):
 *   - tuskaex.com (apex): marketing + auth + every user-app page.
 *     If the user lands on the apex with /trading/terminal, we bounce
 *     them to the trade subdomain so the terminal has a clean origin.
 *   - trade.tuskaex.com: hosts the trading terminal canonically, but
 *     ALSO serves every other page. Previously we redirected non-
 *     terminal traffic back to the apex, but that caused two persistent
 *     production issues: (1) RSC prefetches and TradingView chart
 *     bundles cross-origin to the apex, getting CORS-blocked; (2) some
 *     browsers cached 308 redirects from older middleware builds and
 *     replayed them locally for weeks even after we shipped fixes.
 *     Letting both hosts serve all pages eliminates both problems and
 *     adds no real cost — they're authenticated app pages, not
 *     marketing pages with SEO concerns.
 *
 * The auth cookie is Domain=.tuskaex.com so a single session works on
 * apex AND subdomain. If NEXT_PUBLIC_MARKETING_HOST or
 * NEXT_PUBLIC_TRADE_HOST is unset (local dev), this middleware no-ops.
 *
 * ── Auth-endpoint rate limiting (P1 M4) ─────────────────────────
 * In-memory token bucket layered in front of the gateway as defense
 * in depth. Single-instance deploy assumption — each Next.js process
 * keeps its own counter, so for multi-instance deploys the effective
 * limit is N × this value. For strict cluster-wide limits, swap the
 * `rateLimitStore` Map for a Redis-backed implementation (Upstash,
 * `@upstash/ratelimit`) without changing the surrounding logic.
 *
 * Why in middleware and not the proxy route: middleware runs BEFORE
 * the body is parsed — a flood attack costs us almost nothing, vs
 * the proxy route which would already have ingested the JSON body.
 */

const TRADE_PREFIXES = ['/trading/terminal'];
const NEUTRAL_PREFIXES = ['/api/', '/_next/', '/s/', '/static/', '/images/', '/brand/'];
// The gateway's session cookie names (ACCESS_TOKEN_COOKIE_NAME /
// REFRESH_TOKEN_COOKIE_NAME in backend/packages/common/src/config.py). These
// read `tx_*` once, a name the backend never sets, so on a broker's domain every
// full page load (a refresh, a new tab, "Trade" opened in a new tab) looked
// signed-out and was bounced to /auth/login.
const ACCESS_COOKIE = 'pt_access';
const REFRESH_COOKIE = 'pt_refresh';
const NEUTRAL_EXACT = new Set<string>(['/favicon.ico', '/robots.txt', '/sitemap.xml']);

/* ── Rate-limit configuration ──────────────────────────────────
 * Paths NOT listed here are NOT rate-limited at this layer (the
 * gateway/CDN may still throttle them). Keep the set tight — every
 * map insertion costs memory per IP. */
const RATE_LIMITS: Record<string, { limit: number; windowMs: number }> = {
  '/api/v1/auth/login':           { limit: 5, windowMs: 60_000 },
  '/api/v1/auth/register':        { limit: 3, windowMs: 60_000 },
  '/api/v1/auth/reset-password':  { limit: 3, windowMs: 60_000 },
  '/api/v1/auth/email/start-verification': { limit: 5, windowMs: 60_000 },
  '/api/v1/auth/email/verify-otp':         { limit: 10, windowMs: 60_000 },
  '/api/v1/auth/google':          { limit: 10, windowMs: 60_000 },
};

/* Per-process bucket: key = `${ip}:${path}`, value = recent ts list.
 * Trimmed lazily on each access. Cap on map size prevents
 * unbounded growth from spammy IPs. */
const rateLimitStore = new Map<string, number[]>();
const RATE_LIMIT_MAX_KEYS = 10_000;

function getClientIp(req: NextRequest): string {
  /* Cloudflare → cf-connecting-ip > x-forwarded-for[0] > x-real-ip.
   * Falls back to 'unknown' which buckets all anonymous traffic
   * together — intentionally aggressive for safety. */
  const cf = req.headers.get('cf-connecting-ip');
  if (cf) return cf;
  const xff = req.headers.get('x-forwarded-for');
  if (xff) {
    const first = xff.split(',')[0];
    if (first) return first.trim();
  }
  const real = req.headers.get('x-real-ip');
  if (real) return real;
  return 'unknown';
}

function checkRateLimit(
  path: string,
  ip: string,
): { allowed: true } | { allowed: false; retryAfterSec: number } {
  const config = RATE_LIMITS[path];
  if (!config) return { allowed: true };
  const key = `${ip}:${path}`;
  const now = Date.now();
  const windowStart = now - config.windowMs;
  const prev = rateLimitStore.get(key) ?? [];
  /* Drop expired timestamps so the bucket only counts current-window hits. */
  const timestamps = prev.filter((t) => t > windowStart);
  if (timestamps.length >= config.limit) {
    /* timestamps[0] is the oldest in-window hit. Retry-After is the
     * time until that hit falls out of the window. */
    const oldest = timestamps[0]!;
    const retryAfter = Math.ceil((oldest + config.windowMs - now) / 1000);
    return { allowed: false, retryAfterSec: Math.max(retryAfter, 1) };
  }
  timestamps.push(now);
  rateLimitStore.set(key, timestamps);
  /* LRU-style eviction: when the map exceeds the cap, drop the
   * oldest-inserted key. Map preserves insertion order in JS, so
   * `keys().next().value` is the oldest. */
  if (rateLimitStore.size > RATE_LIMIT_MAX_KEYS) {
    const firstKey = rateLimitStore.keys().next().value;
    if (firstKey !== undefined) rateLimitStore.delete(firstKey);
  }
  return { allowed: true };
}

function isTradePath(path: string): boolean {
  return TRADE_PREFIXES.some((p) => path === p || path.startsWith(p + '/') || path.startsWith(p + '?'));
}

function isNeutral(path: string): boolean {
  if (NEUTRAL_EXACT.has(path)) return true;
  // Files served from public/ (logos, videos, manifest) — never pages.
  if (/\.[a-z0-9]{2,12}$/i.test(path)) return true;
  return NEUTRAL_PREFIXES.some((p) => path.startsWith(p));
}

function isAuthPath(path: string): boolean {
  // /chart is the mobile app's WebView chart, authenticated by ?token=
  // rather than a cookie.
  return path === '/auth' || path.startsWith('/auth/') || path === '/chart';
}

/** True only for a real address-bar navigation.
 *
 * RSC prefetches and sub-resource fetches must never be redirected across
 * origins: the browser CORS-blocks the result and the page half-loads. Next
 * marks them with these headers / the `_rsc` query param. */
function isTopLevelNavigation(req: NextRequest): boolean {
  if (req.headers.get('rsc')) return false;
  if (req.headers.get('next-router-prefetch')) return false;
  if (req.headers.get('next-router-state-tree')) return false;
  if (req.nextUrl.searchParams.has('_rsc')) return false;
  const mode = req.headers.get('sec-fetch-mode');
  if (mode && mode !== 'navigate') return false;
  return true;
}

/** Hostname of the external terminal, or '' when the terminal is still in-app. */
function terminalHost(): string {
  const raw = (process.env.NEXT_PUBLIC_TERMINAL_ORIGIN ?? '').trim();
  if (!raw) return '';
  try {
    return new URL(raw).hostname.toLowerCase();
  } catch {
    return '';
  }
}

export async function middleware(req: NextRequest) {
  // A domain whose broker was deleted or suspended serves nothing at all.
  const reqHost = req.headers.get('host')?.toLowerCase().split(':')[0] ?? '';
  if (isTenantHost(reqHost) && !(await tenantHostIsLive(reqHost))) {
    return siteNotAvailable();
  }

  /* Rate-limit auth endpoints FIRST — before the host-routing logic
   * below. This applies whether the host split is configured or not
   * (local dev gets protection too). */
  const path = req.nextUrl.pathname;
  if (RATE_LIMITS[path]) {
    const ip = getClientIp(req);
    const check = checkRateLimit(path, ip);
    if (!check.allowed) {
      return new NextResponse(
        JSON.stringify({ detail: 'Too many requests. Please wait before retrying.' }),
        {
          status: 429,
          headers: {
            'content-type': 'application/json',
            'retry-after': String(check.retryAfterSec),
            /* Match the proxy's standard cache directive so 429s aren't
             * cached by an intermediate proxy and replayed at the user. */
            'cache-control': 'no-store, no-cache, must-revalidate, max-age=0',
          },
        },
      );
    }
  }

  const host = req.headers.get('host')?.toLowerCase().split(':')[0] ?? '';
  const { pathname, search } = req.nextUrl;

  // Helper: build a non-cacheable redirect. We use 307 (temporary) so a
  // browser can never cache the redirect across deploys; we also set
  // Cache-Control: no-store on the redirect response itself so the cache
  // never holds onto it. Without this, a stale 308 redirect from an older
  // middleware build will persist on every previously-visited browser
  // even after we deploy a fix — the request never even leaves the browser.
  const noCacheRedirect = (url: string) => {
    const r = NextResponse.redirect(url, 307);
    r.headers.set('Cache-Control', 'no-store, no-cache, must-revalidate, max-age=0');
    return r;
  };

  /* ── Terminal split onto its own domain ────────────────────────────
   * When NEXT_PUBLIC_TERMINAL_ORIGIN is set, /trading/terminal only renders
   * on the terminal host. Anywhere else — a bookmark, an old email link,
   * someone typing the URL — is sent to /terminal, the staging route that
   * mints a handoff code and then redirects.
   *
   * Why not redirect straight to the terminal domain from here: the code has
   * to come from an authenticated API call, and middleware cannot make one.
   * Sending the user across without a code lands them on a logged-out
   * terminal with no way to sign in, which is precisely the failure this
   * whole flow exists to avoid.
   *
   * Runs before the marketing/trade host gate so it also covers hosts that
   * gate does not know about. */
  // Only TuskaEx's own hosts bounce. A white-label tenant's custom domain
  // serves its terminal in place — sending its traders to speedtrade.tech would
  // take them off the broker's domain onto someone else's brand.
  const crmHosts = [process.env.NEXT_PUBLIC_MARKETING_HOST, process.env.NEXT_PUBLIC_TRADE_HOST]
    .filter(Boolean)
    .map((h) => String(h).toLowerCase());
  const termHost = terminalHost();

  /* ── White-label tenant domains: login, never marketing ────────────
   * Any host this app serves that is NOT one of TuskaEx's own is a tenant's
   * domain. One build serves them all, so without this a visitor typing a
   * broker's domain lands on TuskaEx's marketing site — someone else's brand,
   * someone else's pricing, on the domain they paid to make theirs.
   *
   * They go to the login screen instead, which is what "Apex mode" already
   * promises in the admin panel: "Visitors landing on the root go straight to
   * login."
   *
   * Only marketing is redirected. /auth, /s/ share links, the API, static
   * assets and every authenticated app route are untouched — a tenant's users
   * need all of those. */
  // Beyond marketing: a visitor with no session on a tenant domain only ever
  // gets the sign-in pages. Signed-in clients reach their app pages as usual.
  const onTenantDomain = isTenantHost(host);
  // The portal is TuskaEx's own "how do you sign in" chooser, linked only from
  // its marketing navbar.
  if (onTenantDomain && pathname === '/auth/portal' && isTopLevelNavigation(req)) {
    return noCacheRedirect(new URL('/auth/login', req.url).toString());
  }
  /* Split layout: a broker with an app subdomain AND their website switched on
   * gets the website on the apex and www, and the client area (sign-in,
   * sign-up, dashboard, terminal) on the app subdomain, e.g.
   *   broker.com / www.broker.com → website
   *   trade.broker.com            → client area
   * One-host brokers (no app subdomain) are unchanged: appHost is ''. */
  const tenantInfo = onTenantDomain ? await tenantHostInfo(host) : null;
  const appHost = tenantInfo?.website ? tenantInfo.appHost : '';
  const onAppHost = Boolean(appHost) && host === appHost;
  const onSiteHost = Boolean(appHost) && host !== appHost;
  // Their website is served on this host: one-host brokers with it on, or the
  // apex/www of a split one — never on the app subdomain.
  const siteHere = Boolean(tenantInfo?.website) && !onAppHost;
  const apexOfApp = appHost.split('.').slice(1).join('.');
  const hasSession = Boolean(
    req.cookies.get(ACCESS_COOKIE)?.value || req.cookies.get(REFRESH_COOKIE)?.value,
  );

  /* The broker's own website lives under /site (src/app/site) and is reached
   * only through its clean URLs on their domain. Nowhere else — TuskaEx's
   * hosts, or a broker with the website off — serves it. */
  if (pathname === '/site' || pathname.startsWith('/site/')) {
    if (siteHere && isTopLevelNavigation(req)) {
      return noCacheRedirect(new URL(pathname.slice(5) || '/', req.url).toString());
    }
    if (onAppHost && apexOfApp && isTopLevelNavigation(req)) {
      return noCacheRedirect(`https://${apexOfApp}${pathname.slice(5) || '/'}${search}`);
    }
    return new NextResponse(null, { status: 404 });
  }
  if (onSiteHost && !isNeutral(pathname) && !SITE_PATHS.includes(pathname)) {
    // Website host: sign-in, sign-up and every client page live on the app
    // host. Only address-bar navigations move across (see isTopLevelNavigation).
    if (!isTopLevelNavigation(req)) return NextResponse.next();
    return noCacheRedirect(`https://${appHost}${pathname}${search}`);
  }
  if (onAppHost && !isNeutral(pathname) && SITE_PATHS.includes(pathname) && isTopLevelNavigation(req)) {
    // App host: its root is the client area; the website's pages are on the apex.
    if (pathname === '/') {
      return noCacheRedirect(new URL(hasSession ? '/dashboard' : '/auth/login', req.url).toString());
    }
    if (apexOfApp) return noCacheRedirect(`https://${apexOfApp}${pathname}${search}`);
  }
  if (onTenantDomain && !isNeutral(pathname) && !isAuthPath(pathname)) {
    // A broker with their website switched on serves THEIR site — a separate
    // site, nothing from TuskaEx's. Any TuskaEx marketing URL goes to their home.
    if (siteHere) {
      if (SITE_PATHS.includes(pathname)) {
        return NextResponse.rewrite(new URL(`/site${pathname === '/' ? '' : pathname}${search}`, req.url));
      }
      if (isTenantBlockedPath(pathname)) {
        if (!isTopLevelNavigation(req)) return NextResponse.next();
        return noCacheRedirect(new URL('/', req.url).toString());
      }
    }
    if (isTenantBlockedPath(pathname) || !hasSession) {
      if (!isTopLevelNavigation(req)) return NextResponse.next();
      return noCacheRedirect(new URL('/auth/login', req.url).toString());
    }
  }
  if (
    termHost && host !== termHost && crmHosts.includes(host)
    && !isNeutral(pathname) && isTradePath(pathname)
  ) {
    if (!isTopLevelNavigation(req)) return NextResponse.next();
    return noCacheRedirect(new URL(`/terminal${search}`, req.url).toString());
  }

  const marketingHost = process.env.NEXT_PUBLIC_MARKETING_HOST;
  const tradeHost = process.env.NEXT_PUBLIC_TRADE_HOST;
  if (!marketingHost || !tradeHost) return NextResponse.next();

  const onMarketing = host === marketingHost.toLowerCase();
  const onTrade = host === tradeHost.toLowerCase();
  if (!onMarketing && !onTrade) return NextResponse.next();

  if (isNeutral(pathname)) return NextResponse.next();

  const trade = isTradePath(pathname);

  // Terminal route on apex → bounce to trade subdomain. Only top-level
  // navigations are redirected — RSC prefetches / sub-resource fetches
  // must stay same-origin so CORS doesn't break them.
  //
  // Unreachable once the terminal has its own domain: the block above has
  // already claimed every /trading/terminal request on a non-terminal host.
  // Kept intact so unsetting NEXT_PUBLIC_TERMINAL_ORIGIN restores the old
  // apex → trade.tuskaex.com behaviour with no other change.
  if (onMarketing && trade) {
    if (!isTopLevelNavigation(req)) return NextResponse.next();
    return noCacheRedirect(`https://${tradeHost}${pathname}${search}`);
  }
  // Trade subdomain → serve every page. We deliberately do NOT redirect
  // back to apex anymore (see the file-level comment for context).
  return NextResponse.next();
}

export const config = {
  matcher: ['/((?!_next/static|_next/image|favicon.ico|images/|charting_library/|datafeeds/).*)'],
  // Node runtime: the broker lookup reads ADMIN_API_INTERNAL_URL at request
  // time and calls the admin service on the internal network.
  runtime: 'nodejs',
};
