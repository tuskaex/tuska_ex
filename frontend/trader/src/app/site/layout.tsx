import type { Metadata } from 'next'
import { getSiteBrand } from '@/lib/siteBrandServer'
import SiteHeader from '@/site/SiteHeader'
import SiteFooter from '@/site/SiteFooter'
import { siteContext } from '@/site/ui'

/**
 * A sub-broker's own website. Reached only through middleware, which rewrites
 * the clean URLs on their domain (/, /markets, ...) to these pages when their
 * website is switched on. Shares nothing with TuskaEx's marketing site, and
 * differs from broker to broker: design (site/themes.ts) and copy
 * (site/content.ts) are chosen per broker.
 */
export async function generateMetadata(): Promise<Metadata> {
  const brand = await getSiteBrand()
  if (!brand) return {}
  const { content } = await siteContext()
  return {
    // absolute: the root layout's "%s — TuskaEx" template must not wrap it.
    title: { absolute: `${brand.name} — ${content.headline}`, template: `%s | ${brand.name}` },
    description: content.subheadline,
    applicationName: brand.name,
    openGraph: { siteName: brand.name, title: brand.name, description: content.subheadline },
  }
}

export default async function BrokerSiteLayout({ children }: { children: React.ReactNode }) {
  const { brand, theme, content } = await siteContext()
  return (
    <div
      className={`site-root min-h-screen antialiased ${theme.page}`}
      style={{ ['--site-accent' as string]: brand.color, ['--site-head' as string]: theme.headFont, fontFamily: theme.font }}
    >
      {/* Page still scrolls (wheel, touch, keys); only the scrollbar is hidden. */}
      <style>
        {'.site-root h1,.site-root h2,.site-root h3{font-family:var(--site-head)}' +
          'html,body{scrollbar-width:none;-ms-overflow-style:none}html::-webkit-scrollbar,body::-webkit-scrollbar{display:none}'}
      </style>
      <SiteHeader brand={brand} t={theme} cta={content.primaryCta} />
      <main>{children}</main>
      <SiteFooter brand={brand} t={theme} tagline={content.footerTagline} />
    </div>
  )
}
