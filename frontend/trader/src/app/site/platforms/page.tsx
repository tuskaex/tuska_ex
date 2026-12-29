import type { Metadata } from 'next'
import { Card, CtaBand, PageHero, Section, SectionTitle, siteContext } from '@/site/ui'

export const metadata: Metadata = { title: 'Platforms' }

export default async function PlatformsPage() {
  const ctx = await siteContext()
  const { brand, theme: t, content: c } = ctx
  return (
    <>
      <PageHero t={t} eyebrow="Platforms" title={c.platformsTitle} intro={c.platformsIntro} />
      <Section t={t}>
        <div className={`grid gap-5 ${brand.code ? 'md:grid-cols-3' : 'md:grid-cols-2'}`}>
          {brand.code && (
            <Card t={t} className="p-7">
              <p className="text-xs font-semibold uppercase tracking-wide text-[var(--site-accent)]">Windows</p>
              <h3 className={`mt-2 text-xl font-bold ${t.heading}`}>{brand.name} Terminal</h3>
              <p className={`mt-2 text-sm leading-relaxed ${t.body}`}>
                Our desktop terminal for Windows 10 and 11: live watchlist, charts, one-click trading and your
                positions in one window.
              </p>
              <a href="/download/terminal" className={`mt-5 inline-block px-5 py-2.5 text-sm font-semibold ${t.button}`}>
                Download for Windows
              </a>
            </Card>
          )}
          <Card t={t} className="p-7">
            <p className="text-xs font-semibold uppercase tracking-wide text-[var(--site-accent)]">Desktop</p>
            <h3 className={`mt-2 text-xl font-bold ${t.heading}`}>Web terminal</h3>
            <p className={`mt-2 text-sm leading-relaxed ${t.body}`}>
              Full-screen charts, the order panel, positions and history side by side. Works in Chrome, Edge, Safari and Firefox.
            </p>
            <a href="/auth/login" className="mt-5 inline-block text-sm font-semibold text-[var(--site-accent)]">Open the terminal →</a>
          </Card>
          <Card t={t} className="p-7">
            <p className="text-xs font-semibold uppercase tracking-wide text-[var(--site-accent)]">Mobile</p>
            <h3 className={`mt-2 text-xl font-bold ${t.heading}`}>On your phone</h3>
            <p className={`mt-2 text-sm leading-relaxed ${t.body}`}>
              The same account on a touch layout. Add it to your home screen from the browser menu for app-like access.
            </p>
            <a href="/auth/login" className="mt-5 inline-block text-sm font-semibold text-[var(--site-accent)]">Log in on mobile →</a>
          </Card>
        </div>
      </Section>
      <Section t={t} muted>
        <SectionTitle t={t} title={c.whyTitle} intro={c.whyIntro} />
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {c.features.map((f) => (
            <Card key={f.title} t={t}>
              <h3 className={`font-semibold ${t.heading}`}>{f.title}</h3>
              <p className={`mt-2 text-sm leading-relaxed ${t.body}`}>{f.text}</p>
            </Card>
          ))}
        </div>
      </Section>
      <CtaBand ctx={ctx} />
    </>
  )
}
