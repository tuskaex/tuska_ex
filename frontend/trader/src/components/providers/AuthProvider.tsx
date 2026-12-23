'use client';

import { useEffect, useRef } from 'react';
import { useAuthStore, markSessionStarted } from '@/stores/authStore';
import { usePlatformStatusStore } from '@/stores/platformStatusStore';
import { useRouter, usePathname } from 'next/navigation';
import toast from 'react-hot-toast';
import { redeemHandoffFromUrl } from '@/lib/terminalHandoff';
import { isMarketingPath } from '@/config/marketingPaths';

const STAFF_ROLES = new Set(['admin', 'super_admin', 'employee', 'manager', 'support']);

/** Single source of truth for "this URL renders without auth": the marketing
 *  site, the public trade-share short URLs, /auth/*, and the hand-off screen.
 *
 *  The marketing list itself lives in config/marketingPaths — middleware needs
 *  the same set to keep TuskaEx's marketing off a white-label tenant's domain,
 *  and two copies of it would drift. */
function isPublicPath(pathname: string | null | undefined): boolean {
  if (!pathname) return false;
  if (pathname.startsWith('/auth')) return true;
  if (pathname.startsWith('/s/')) return true;       // public share-trade short links
  /* The cross-domain hand-off hold screen. Not public in the sense of
   * "unauthenticated users may use it" — it is listed so it can PAINT before
   * auth resolves. Everything else in this app is fine rendering nothing during
   * that window; this page is the one thing standing between a Trade click and
   * the address bar changing to another domain, so a blank gap there is exactly
   * what it exists to prevent.
   *
   * The page does its own auth gate: it waits for isAuthenticated before
   * minting a handoff code, and sends an unauthenticated visitor to
   * /auth/login itself, since being on this list opts it out of the redirect
   * effect below. */
  if (pathname === '/terminal') return true;
  /* The embedded chart (mobile app WebView). It authenticates its own API and
   * WS calls from the ?token= query param (see app/chart/page.tsx), so the
   * cookie-session guard must not bounce it: a client-side push to
   * /auth/login rendered the web sign-in form inside the app's chart. */
  if (pathname.startsWith('/chart')) return true;
  // A broker's own website (src/app/site): its clean URLs on their domain.
  if (pathname === '/site' || pathname.startsWith('/site/') || pathname === '/account-types') return true;
  return isMarketingPath(pathname);
}

function MaintenanceScreen() {
  return (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 9999,
      background: '#050707',
      display: 'flex', flexDirection: 'column',
      alignItems: 'center', justifyContent: 'center',
      gap: 16, padding: 24,
    }}>
      <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="#facc15" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
        <path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/>
        <line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>
      </svg>
      <h1 style={{ color: '#f9fafb', fontSize: 22, fontWeight: 700, margin: 0 }}>
        Platform Under Maintenance
      </h1>
      <p style={{ color: '#9ca3af', fontSize: 14, textAlign: 'center', maxWidth: 360, margin: 0 }}>
        We&apos;re performing scheduled maintenance. Trading and account features are temporarily unavailable. Please check back shortly.
      </p>
    </div>
  );
}

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const { isInitialized, isAuthenticated, user, loadUser, logout } = useAuthStore();
  const maintenance = usePlatformStatusStore((s) => s.maintenance_mode);
  const fetchStatus = usePlatformStatusStore((s) => s.fetch);
  const router = useRouter();
  const pathname = usePathname();
  const hasLoaded = useRef(false);
  const kickedRef = useRef(false);

  useEffect(() => {
    if (hasLoaded.current) return;
    hasLoaded.current = true;
    /* A `?handoff=` code means we just arrived from the CRM, which lives on a
     * different registrable domain — so this domain holds no auth cookie yet.
     * Redeem it BEFORE loadUser(), or the /auth/me call 401s and the redirect
     * effect below bounces the user to /auth/login on the terminal domain,
     * where there is nothing for them to log into.
     *
     * No-ops (no request at all) when the URL carries no code, which is every
     * page load on the CRM itself. */
    void (async () => {
      // A redeemed hand-off is the one way a session appears on this domain
      // without anyone signing in here, so it has to record that it did.
      // Without this, loadUser() below would see no session hint, skip the
      // call entirely and show a freshly arrived trader the logged-out site.
      if (await redeemHandoffFromUrl()) markSessionStarted();
      await loadUser();
    })();
  }, [loadUser]);

  useEffect(() => {
    fetchStatus();
    const id = setInterval(fetchStatus, 20000);
    return () => clearInterval(id);
  }, [fetchStatus]);

  /* Presence heartbeat: while a user is signed in, ping /auth/me every 60s
   * so the gateway refreshes the `presence:user:<id>` Redis key (5-min TTL).
   * Without this, idle traders on a page that doesn't auto-poll would drop
   * out of the admin's online list within minutes. The hit is cheap — same
   * endpoint already used at boot, no payload changes — and it doubles as
   * a session-validity check (a 401 will route us through logout). Pause
   * the interval when the tab is hidden to avoid wasting requests. */
  useEffect(() => {
    if (!isAuthenticated) return;
    let timer: ReturnType<typeof setInterval> | null = null;
    const ping = () => { void loadUser(); };
    const start = () => {
      if (timer) return;
      timer = setInterval(ping, 60_000);
    };
    const stop = () => {
      if (timer) { clearInterval(timer); timer = null; }
    };
    const onVisibility = () => {
      if (document.visibilityState === 'visible') {
        ping();          // refresh immediately when user returns
        start();
      } else {
        stop();
      }
    };
    if (document.visibilityState === 'visible') start();
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      stop();
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [isAuthenticated, loadUser]);

  /* Maintenance ON + signed-in non-staff user → force logout once and route to login. */
  useEffect(() => {
    if (!isInitialized || !isAuthenticated) return;
    if (!maintenance) {
      kickedRef.current = false;
      return;
    }
    const isStaff = !!user && STAFF_ROLES.has(user.role);
    if (isStaff) return;
    if (kickedRef.current) return;
    kickedRef.current = true;
    logout();
    toast.error('Platform is under maintenance. You have been signed out.', { duration: 6000 });
    router.push('/auth/login');
  }, [maintenance, isAuthenticated, isInitialized, user, logout, router]);

  useEffect(() => {
    if (!isInitialized) return;
    const isAuthPage = pathname?.startsWith('/auth');
    const isSharePage = pathname?.startsWith('/s/');
    const isPublic = isPublicPath(pathname);

    if (!isAuthenticated && !isAuthPage && !isPublic) {
      router.push('/auth/login');
    } else if (isAuthenticated && (isAuthPage || pathname === '/')) {
      // Don't redirect authenticated users away from public share pages —
      // the short link should open the same card regardless of auth state.
      if (!isSharePage) router.push('/dashboard');
    }
  }, [isInitialized, isAuthenticated, pathname, router]);

  /* Skip loading screen for landing & auth pages — render immediately */
  if (!isInitialized) {
    const isPublicPage = isPublicPath(pathname);

    /* Already know maintenance is ON from persisted store → block immediately */
    if (!isPublicPage && maintenance) return <MaintenanceScreen />;

    if (isPublicPage) return <>{children}</>;

    return null;
  }

  /* Maintenance ON + authenticated non-staff → block entire page with overlay */
  const isStaff = !!user && STAFF_ROLES.has(user.role);
  if (maintenance && !isStaff) {
    return <MaintenanceScreen />;
  }

  return <>{children}</>;
}
