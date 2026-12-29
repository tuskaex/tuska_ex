import type { Metadata } from 'next'
import LiveQuotes from '@/site/LiveQuotes'
import { Card, CtaBand, PageHero, Section, SectionTitle, siteContext } from '@/site/ui'

export const metadata: Metadata = { title: 'Markets' }

const CLASSES = [
  { name: 'Currencies', text: 'Major, minor and cross currency pairs, around the clock from Monday to Friday.' },
  { name: 'Metals', text: 'Gold and silver against the US dollar — classic safe-haven markets.' },
  { name: 'Indices', text: 'The world’s leading stock indices as CFDs, long or short.' },
  { name: 'Energies', text: 'Oil and other energy contracts, driven by global supply and demand.' },
  { name: 'Crypto', text: 'Bitcoin, Ethereum and other major coins as CFDs — no wallet needed.' },
]

export default async function MarketsPage() {
  const ctx = await siteContext()
  const { theme: t, content: c } = ctx
  return (
    <>
      <PageHero t={t} eyebrow="Markets" title={c.marketsPageTitle} intro={c.marketsPageIntro} />
      <Section t={t}>
        <SectionTitle t={t} title={c.marketsTitle} intro={c.marketsIntro} />
        <LiveQuotes t={t} />
      </Section>
      <Section t={t} muted>
        <SectionTitle t={t} title="What you can trade" />
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {CLASSES.map((m) => (
            <Card key={m.name} t={t}>
              <h3 className={`text-lg font-semibold ${t.heading}`}>{m.name}</h3>
              <p className={`mt-2 text-sm leading-relaxed ${t.body}`}>{m.text}</p>
            </Card>
          ))}
        </div>
      </Section>
      <CtaBand ctx={ctx} />
    </>
  )
}
