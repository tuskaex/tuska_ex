/**
 * A sub-broker's own website — who it belongs to and where it lives.
 *
 * The site (src/app/site) is separate from TuskaEx's marketing site: its own
 * layout, design and copy, wearing only the broker's name, logo, colour,
 * contacts and legal entity (Admin → Sub-brokers → Website). No 'use client' /
 * 'server-only': middleware, the server resolver (siteBrandServer.ts) and the
 * site's client components share it.
 */

export type SiteBrand = {
  name: string;
  /** Operating company named in the footer and legal pages. */
  legalName: string;
  /** "" when not set — the site hides that contact. */
  supportEmail: string;
  supportPhone: string;
  address: string;
  /** Same-origin logo URL, or null (the name is shown as a wordmark). */
  logoUrl: string | null;
  /** `#RRGGBB` — buttons, links and accents. */
  color: string;
  /** The broker's own copy; "" = the template's default wording. */
  headline: string;
  subheadline: string;
  about: string;
  /** Chooses copy variants and (when template is '') the design. */
  seed: number;
  /** 'light' | 'dark' | 'bold' | 'minimal', or '' = automatic. */
  template: string;
  /** Public code (ADM…): names the desktop-terminal download. */
  code: string;
};

export const DEFAULT_SITE_COLOR = '#D60101';

/**
 * The website's URLs on the broker's domain. Middleware rewrites each to the
 * matching page under /site; '/' is the site's home. None collides with an app
 * route (the client portal keeps /accounts, /dashboard, ...).
 */
export const SITE_PATHS = [
  '/', '/markets', '/account-types', '/platforms', '/about', '/contact',
  '/terms', '/privacy', '/risk',
  // Desktop terminal installer, named after the broker (app/site/download).
  '/download/terminal',
];
