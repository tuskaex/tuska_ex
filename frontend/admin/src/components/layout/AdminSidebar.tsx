'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { cn } from '@/lib/utils';
import { useTenantBrand } from '@/hooks/useTenantBrand';
import { monogram } from '@/lib/tenantBrand';
import { adminApi } from '@/lib/api';
import {
  LayoutDashboard, Users, CandlestickChart, Wallet, Landmark, Radio,
  Settings, Sliders, BarChart3, Gift, Image, LineChart, HeadphonesIcon,
  UserCog, ChevronDown, ChevronRight, Network, Share2, PlugZap,
  DollarSign, Percent, ArrowLeftRight, PanelLeftClose, PanelLeft,
  Receipt, Layers, ShieldCheck, ScrollText, BookOpen, X, Palette, Globe,
} from 'lucide-react';

interface NavItem {
  label: string;
  href?: string;
  icon: any;
  badge?: number;
  perm?: string;
  /** Usable by a white-label sub-admin.
   *
   * The admin API fails closed: dependencies.py refuses a sub_admin any route
   * not marked tenant_safe, because an unscoped list would hand a tenant every
   * OTHER broker's clients. Only users.py and deposits.py carry that mark;
   * branding is reachable because it is guarded by ownership instead.
   *
   * Everything else 403s — so without this the sidebar offered a tenant 15
   * sections, 12 of which answered "not available to white-label sub-admins".
   * Mirrors the backend by hand; if a route gains tenant_safe, add it here too. */
  tenantSafe?: boolean;
  /** Permission a sub-admin needs when it differs from the platform's `perm`
   *  (e.g. Settings: super admin on the platform, settings.view for a tenant). */
  tenantPerm?: string;
  children?: { label: string; href: string; perm?: string }[];
}

const NAV_ITEMS: NavItem[] = [
  // Pool-scoped since dashboard_service learned `scope_ids`: a sub-admin reads
  // their own clients' totals, an admin still reads the platform's. Carries a
  // perm now so the menu entry and the API agree — the route asks for
  // analytics.view, and a sub-admin without it would otherwise see the entry
  // and get a 403 on click. Super-admins hold '*', so nothing changes for them.
  { tenantSafe: true, label: 'Dashboard', href: '/dashboard', icon: LayoutDashboard, perm: 'analytics.view' },
  { tenantSafe: true, label: 'Users', href: '/users', icon: Users, perm: 'users.view' },
  { tenantSafe: true, label: 'Online users', href: '/users/online', icon: Radio, perm: 'users.view' },
  {
    tenantSafe: true,
    label: 'Identity verification',
    href: '/kyc',
    icon: ShieldCheck,
    perm: 'kyc.view',
  },
  { tenantSafe: true, label: 'Trades', href: '/trades', icon: CandlestickChart, perm: 'trades.view' },
  { tenantSafe: true, label: 'Book Management', href: '/book', icon: BookOpen, perm: 'trades.view' },
  // Platform only (not tenantSafe): which liquidity provider the whole platform uses.
  { label: 'LP Connection', href: '/lp-connection', icon: PlugZap, perm: 'config.view' },
  { tenantSafe: true, label: 'Deposits', href: '/deposits', icon: Wallet, perm: 'deposits.view' },
  { tenantSafe: true, label: 'Transactions', href: '/transactions', icon: Receipt, perm: 'deposits.view' },
  // Pool-scoped: a sub-broker sees and edits only their own banks (owner_admin_id).
  { tenantSafe: true, label: 'Banks', href: '/banks', icon: Landmark, perm: 'banks.view' },
  // Per sub-broker (owner_admin_id): their clients are offered their own types once they define any.
  { tenantSafe: true, label: 'Account types', href: '/account-types', icon: Layers, perm: 'config.view' },
  {
    // Per sub-broker: their own charges, spreads (on their clients' live price) and swaps.
    tenantSafe: true,
    label: 'Config', icon: Sliders, perm: 'config.view',
    children: [
      { label: 'Overview', href: '/config' },
      { label: 'Charges', href: '/config/charges' },
      { label: 'Spreads', href: '/config/spreads' },
      { label: 'Swaps', href: '/config/swaps' },
    ],
  },
  // Social, Business: pool-scoped (their own clients' masters, IBs, referrals); own plans + MLM.
  { tenantSafe: true, label: 'Social', href: '/social', icon: Share2, perm: 'social.view' },
  {
    tenantSafe: true,
    label: 'Business', icon: Network, perm: 'ib.view',
    children: [
      { label: 'Overview', href: '/business' },
      { label: 'IB Program', href: '/business/ib' },
      { label: 'Sub-Broker', href: '/business/sub-broker' },
      { label: 'Copy Masters', href: '/business/masters' },
      { label: 'MLM Config', href: '/business/mlm' },
    ],
  },
  // exposure.view, not analytics.view: that is the Dashboard grant, and sharing
  // it showed Analytics to every tenant given a Dashboard. Pool-scoped server-side.
  { tenantSafe: true, label: 'Analytics', href: '/analytics', icon: BarChart3, perm: 'exposure.view' },
  { tenantSafe: true, label: 'Audit logs', href: '/audit-logs', icon: ScrollText, perm: 'audit_logs.view' },
  // Own permission; a sub-broker sees only actions in their own panel (audit_logs.tenant_id).
  { tenantSafe: true, label: 'Admin audit logs', href: '/admin-audit-logs', icon: ScrollText, perm: 'admin_audit_logs.view' },
  // Bonus, Banners: per sub-broker (owner_admin_id), clients see only their owner's.
  { tenantSafe: true, label: 'Bonus', href: '/bonus', icon: Gift, perm: 'bonus.view' },
  { tenantSafe: true, label: 'Banners', href: '/banners', icon: Image, perm: 'banners.view' },
  // Platform-only: custom indicators are shared by every tenant.
  { label: 'Indicators', href: '/indicators', icon: LineChart, perm: 'indicators.view' },
  { tenantSafe: true, label: 'Support', href: '/support', icon: HeadphonesIcon, perm: 'tickets.view' },
  // A sub-broker manages their own team here (staff.manage); platform: super admin.
  { tenantSafe: true, label: 'Employees', href: '/employees', icon: UserCog, perm: '_super_admin', tenantPerm: 'staff.manage' },
  { label: 'Sub-brokers', href: '/sub-admins', icon: ShieldCheck, perm: '_super_admin' },
  // No perm: a sub-admin edits its own brand, a super-admin the platform's.
  // NOT tenantSafe any more. A tenant still OWNS a brand — their row carries it
  // and their clients render it — but the platform owner configures it, from
  // Sub-admins → (the tenant) → Branding. The backend agrees:
  // assert_may_manage_branding is super_admin-only, so leaving this entry
  // visible would offer a tenant a section that 403s on open.
  // "White-label" read as "brand my tenants", which is what a super-admin comes
  // here to do — but this screen edits the PLATFORM's own row. Three tenants in
  // a row were branded onto TuskaEx's row from here and stayed unbranded on
  // their own domains. The label now says whose brand it is; the tenants' live
  // under Sub-admins → [tenant] → Branding.
  { label: 'Whitelabel', href: '/branding', icon: Palette, perm: '_super_admin' },
  { label: 'Whitelabel-List', href: '/white-labels', icon: Globe, perm: '_super_admin' },
  // Platform staff: the super admin's page as before. A sub-broker (settings.view) gets
  // the same page limited to the settings they may set for their own clients.
  { tenantSafe: true, label: 'Settings', href: '/settings', icon: Settings, perm: '_super_admin', tenantPerm: 'settings.view' },
];

export default function AdminSidebar({
  mobileOpen = false,
  onClose,
}: {
  mobileOpen?: boolean;
  onClose?: () => void;
} = {}) {
  const pathname = usePathname();
  const [collapsed, setCollapsed] = useState(false);
  const brand = useTenantBrand();
  const [isMobile, setIsMobile] = useState(false);
  /* Collapsed by default. These were hard-coded open ('Config', 'Business'),
     which pushed nine sub-items into the list on every page and shoved half the
     nav below the fold — Analytics onwards needed a scroll to reach.
     The group holding the current page is the exception: land on
     /config/spreads and Config opens, so the sidebar still shows where you are.
     Computed once, in a lazy initialiser, so it seeds the state rather than
     re-asserting itself and re-opening a group the user just closed. */
  const [expandedGroups, setExpandedGroups] = useState<string[]>(() =>
    NAV_ITEMS
      .filter((item) => item.children?.some((c) => pathname?.startsWith(c.href)))
      .map((item) => item.label),
  );
  const [permissions, setPermissions] = useState<string[]>(['*']);
  // Empty, not 'super_admin', until /auth/me answers. The optimistic default
  // showed every `_super_admin` entry — Employees, Sub-admins, Settings — to
  // whoever was signing in, including a sub-admin who will be refused all three
  // by the API. Permissions stay optimistic so the ordinary menu still paints
  // immediately; only the super-admin-only entries wait to be confirmed.
  const [employeeRole, setEmployeeRole] = useState<string>('');
  const [role, setRole] = useState<string>('');

  // Track viewport so the desktop "collapse" state never hides labels in the
  // mobile drawer (the drawer is always full-width on phones).
  useEffect(() => {
    const mq = window.matchMedia('(max-width: 767px)');
    const update = () => setIsMobile(mq.matches);
    update();
    mq.addEventListener('change', update);
    return () => mq.removeEventListener('change', update);
  }, []);

  // Close the mobile drawer whenever the route changes.
  useEffect(() => {
    onClose?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pathname]);

  // On phones the drawer is always expanded; collapse is a desktop-only affordance.
  const showLabels = !collapsed || isMobile;

  useEffect(() => {
    (async () => {
      try {
        const me = await adminApi.get<{ permissions: string[]; employee_role: string; role: string }>('/auth/me');
        setPermissions(me.permissions || []);
        setEmployeeRole(me.employee_role || '');
        setRole(me.role || 'unknown');
      } catch {
        // Unknown caller: show only the pool-scoped sections, never more.
        setPermissions([]);
        setRole('unknown');
      }
    })();
  }, []);

  const hasAccess = (perm?: string) => {
    if (!perm) return true;
    if (permissions.includes('*')) return true;
    if (perm === '_super_admin') return employeeRole === 'super_admin';
    return permissions.includes(perm);
  };

  const toggleGroup = (label: string) => {
    setExpandedGroups((prev) =>
      prev.includes(label) ? prev.filter((g) => g !== label) : [...prev, label]
    );
  };

  const isActive = (href?: string) => href && pathname === href;

  /* A sub-admin only sees what the API will actually serve them. Showing a
     door the backend answers 403 on is worse than not showing it: they click
     it, get "not available to white-label sub-admins", and reasonably conclude
     the product is broken. */
  // A sub_admin sees a section only when it is pool-scoped (tenantSafe) AND
  // they were granted its permission (tenantPerm when it differs). Sub-brokers
  // and Whitelabel remain platform-only.
  // Until /auth/me answers, a sub-admin's role is unknown; nothing is shown
  // rather than the optimistic full menu.
  const isPlatformStaff = role === 'admin' || role === 'super_admin';
  const visibleItems = role === ''
    ? []
    : NAV_ITEMS
      .filter(item => isPlatformStaff || item.tenantSafe)
      .filter(item => hasAccess(isPlatformStaff ? item.perm : (item.tenantPerm ?? item.perm)));

  return (
    <div className={cn(
      'flex flex-col h-full glass-card border-r border-border-primary/50 transition-all duration-300',
      // Mobile: off-canvas drawer, fixed and slides in/out.
      'fixed inset-y-0 left-0 z-50 w-60 max-w-[82vw] -translate-x-full',
      mobileOpen && 'translate-x-0 shadow-2xl',
      // Desktop (md+): in-flow flex child, collapsible.
      'md:static md:z-auto md:translate-x-0 md:max-w-none md:shadow-none',
      collapsed ? 'md:w-14' : 'md:w-60',
    )}>
      {/* Header */}
      <div className="flex items-center h-14 px-3 border-b border-border-primary/40">
        {/* Two logo files, swapped by CSS rather than by reading the theme in
            JS. The `dark` class is on <html> before first paint, so this has no
            flash and no hydration mismatch — a JS swap would have both.
            The wordmark's type is near-black and was all but invisible against
            the dark sidebar. */}
        {brand.logoUrl ? (
          /* SOMEBODY uploaded a logo — a tenant on their own panel, or the
             operator on Platform brand. Same rendering either way: one <img>,
             no light/dark swap, because the two-file swap below exists only
             because the BUNDLED wordmark is near-black and an uploaded logo is
             whatever it is. */
          <Link href="/" className="flex items-center min-w-0 h-7">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={brand.logoUrl}
              alt={brand.brandName || ''}
              className={cn('object-contain shrink-0', showLabels ? 'h-7 w-auto' : 'w-7 h-7 mx-auto')}
            />
          </Link>
        ) : brand.isTenant ? (
          /* A tenant's own back office with no logo uploaded: their name as
             text — and while the lookup is in flight, nothing at all. Never
             TuskaEx's mark; this panel is sold to them as theirs. */
          <Link href="/" className="flex items-center min-w-0 h-7">
            {showLabels && brand.brandName ? (
              <span className="text-sm font-semibold text-text-primary truncate">{brand.brandName}</span>
            ) : brand.brandName ? (
              /* Collapsed rail: their initial rather than a hole. */
              <span className="w-7 h-7 mx-auto shrink-0 rounded-md bg-accent/15 text-accent text-xs font-semibold flex items-center justify-center">
                {monogram(brand.brandName)}
              </span>
            ) : null}
          </Link>
        ) : !showLabels ? (
          <>
            <img src="/logo.png" alt="TuskaEx" className="w-7 h-7 object-contain mx-auto dark:hidden" />
            <img src="/tuskaex-logo-light.png" alt="TuskaEx" className="hidden w-7 h-7 object-contain mx-auto dark:block" />
          </>
        ) : (
          <Link href="/" className="flex items-center min-w-0">
            <img src="/tuskaex-logo.png" alt="TuskaEx" className="h-7 w-auto object-contain shrink-0 dark:hidden" />
            <img src="/tuskaex-logo-light.png" alt="TuskaEx" className="hidden h-7 w-auto object-contain shrink-0 dark:block" />
          </Link>
        )}
        {/* Desktop collapse toggle */}
        <button
          onClick={() => setCollapsed(!collapsed)}
          className={cn('hidden md:block p-1.5 text-text-tertiary hover:text-accent transition-fast rounded-md hover:bg-accent/10', !collapsed && 'ml-auto')}
        >
          {collapsed ? <PanelLeft size={16} /> : <PanelLeftClose size={16} />}
        </button>
        {/* Mobile close button */}
        <button
          onClick={() => onClose?.()}
          className="md:hidden ml-auto p-1.5 text-text-tertiary hover:text-accent transition-fast rounded-md hover:bg-accent/10"
          aria-label="Close menu"
        >
          <X size={18} />
        </button>
      </div>

      {/* Nav */}
      <nav className="flex-1 overflow-y-auto py-2">
        {visibleItems.map((item) => {
          if (item.children) {
            const isExpanded = expandedGroups.includes(item.label);
            const hasActiveChild = item.children.some((c) => pathname?.startsWith(c.href));
            return (
              <div key={item.label}>
                <button
                  onClick={() => toggleGroup(item.label)}
                  className={cn(
                    'w-full flex items-center gap-2 px-3 py-2 text-xs font-medium transition-fast rounded-md mx-1',
                    hasActiveChild ? 'text-accent bg-accent/8' : 'text-text-secondary hover:text-text-primary hover:bg-bg-hover',
                  )}
                >
                  <item.icon size={16} />
                  {showLabels && (
                    <>
                      <span className="flex-1 text-left">{item.label}</span>
                      {isExpanded ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
                    </>
                  )}
                </button>
                {isExpanded && showLabels && (
                  <div className="ml-4 border-l border-border-primary">
                    {item.children.filter(c => hasAccess(c.perm)).map((child) => (
                      <Link
                        key={child.href}
                        href={child.href}
                        className={cn(
                          'block pl-4 pr-3 py-1.5 text-xs transition-fast',
                          isActive(child.href)
                            ? 'text-accent border-l-2 border-accent -ml-px font-semibold'
                            : 'text-text-tertiary hover:text-text-primary hover:text-accent/80',
                        )}
                      >
                        {child.label}
                      </Link>
                    ))}
                  </div>
                )}
              </div>
            );
          }

          return (
            <Link
              key={item.label}
              href={item.href!}
              className={cn(
                'flex items-center gap-2 px-3 py-2 text-xs font-medium transition-fast relative rounded-md mx-1',
                isActive(item.href)
                  ? 'nav-active'
                  : 'text-text-secondary hover:text-text-primary hover:bg-bg-hover',
              )}
            >
              <item.icon size={16} />
              {showLabels && (
                <>
                  <span>{item.label}</span>
                  {item.badge && item.badge > 0 && (
                    <span className="ml-auto px-1.5 py-0.5 text-xxs bg-sell/20 text-sell rounded-sm tabular-nums">
                      {item.badge}
                    </span>
                  )}
                </>
              )}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
