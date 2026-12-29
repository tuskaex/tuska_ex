import { adminApi } from '@/lib/api';

/**
 * Where an admin belongs after signing in.
 *
 * The dashboard (`analytics.view`) is pool-scoped, so a white-label sub-admin
 * who holds that permission lands there and sees their own clients' figures,
 * like everyone else. A sub-admin without it goes to /users, the section they
 * run their day from — sending them to a page they can't open would greet them
 * with a "permission required" error.
 *
 * Falls back to /dashboard on any failure. A super-admin briefly seeing the
 * generic landing is harmless.
 */
export async function landingRouteForCurrentAdmin(): Promise<string> {
  try {
    const me = await adminApi.get<{ role?: string; permissions?: string[] }>('/auth/me');
    if (me?.role !== 'sub_admin' && me?.role !== 'tenant_staff') return '/dashboard';
    return me.permissions?.includes('analytics.view') ? '/dashboard' : '/users';
  } catch {
    return '/dashboard';
  }
}
