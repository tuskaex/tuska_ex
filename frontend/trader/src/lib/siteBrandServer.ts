import { cache } from 'react';
import { isTenantHost } from '@/lib/tenantHost';
import { logoUrlFor, resolveBrand, servedHost } from '@/lib/brandServer';
import { DEFAULT_SITE_COLOR, type SiteBrand } from '@/lib/siteBrand';
import { seedFrom } from '@/site/content';

/**
 * A readable name for a broker who has not set a brand name yet:
 * "www.tradersx.us" -> "Tradersx", "app.high-trade.co.uk" -> "High Trade".
 * The bare domain read as a placeholder in every heading and sentence.
 */
export function nameFromDomain(domain: string): string {
  const labels = domain.toLowerCase().split('.').filter(Boolean);
  while (labels.length > 2 && ['www', 'app'].includes(labels[0] as string)) labels.shift();
  const word = (labels[0] || '').replace(/[-_]+/g, ' ').trim();
  if (!word) return 'Broker';
  return word.replace(/\b\w/g, (c) => c.toUpperCase());
}

/**
 * The broker whose website this request is for, or null when there is none
 * (TuskaEx's own host, an unknown domain, or a broker with the website off).
 * Resolved on the server so the first HTML already carries the broker's name.
 * Cached per request: the layout, the page and generateMetadata share it.
 */
export const getSiteBrand = cache(async (): Promise<SiteBrand | null> => {
  const host = await servedHost();
  if (!isTenantHost(host)) return null;
  const { brand } = await resolveBrand(host);
  if (!brand?.website_enabled) return null;
  const domain = host.split(':')[0] || host;
  const name = (brand.brand_name || '').trim() || nameFromDomain(domain);
  return {
    name,
    legalName: (brand.company_legal_name || '').trim() || name,
    supportEmail: (brand.support_email || '').trim(),
    supportPhone: (brand.support_whatsapp || '').trim(),
    address: (brand.company_address || '').trim(),
    logoUrl: logoUrlFor(brand.logo_url),
    color: (brand.brand_color || '').trim() || DEFAULT_SITE_COLOR,
    headline: (brand.website_headline || '').trim(),
    subheadline: (brand.website_subheadline || '').trim(),
    about: (brand.website_about || '').trim(),
    // No seed set: derive one from the domain, so every broker differs.
    seed: typeof brand.website_seed === 'number' ? brand.website_seed : seedFrom(domain.replace(/^www\./, '')),
    template: (brand.website_template || '').trim(),
    code: (brand.public_code || '').trim().toUpperCase(),
  };
});
