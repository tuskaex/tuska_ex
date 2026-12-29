import type { Metadata } from 'next'
import { CtaBand, PageHero, Section, siteContext } from '@/site/ui'

export const metadata: Metadata = { title: 'About' }

export default async function AboutPage() {
  const ctx = await siteContext()
  const { brand, theme: t, content: c } = ctx
  return (
    <>
      <PageHero t={t} eyebrow="About" title={`About ${brand.name}`} />
      <Section t={t}>
        <div className="grid gap-12 lg:grid-cols-3">
          <div className={`space-y-5 text-base leading-relaxed lg:col-span-2 ${t.body}`}>
            {c.aboutParagraphs.map((p) => <p key={p}>{p}</p>)}
          </div>
          <div className={`${t.card} ${t.radius} p-6 text-sm`}>
            <p className={`font-semibold ${t.heading}`}>Company</p>
            <p className={`mt-2 ${t.body}`}>{brand.legalName}</p>
            {brand.address && <p className={`mt-1 whitespace-pre-line ${t.subtle}`}>{brand.address}</p>}
            {brand.supportEmail && (
              <p className="mt-4"><a href={`mailto:${brand.supportEmail}`} className="font-semibold text-[var(--site-accent)]">{brand.supportEmail}</a></p>
            )}
          </div>
        </div>
      </Section>
      <CtaBand ctx={ctx} />
    </>
  )
}
