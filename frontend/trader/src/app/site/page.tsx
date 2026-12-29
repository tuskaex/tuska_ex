import Link from 'next/link'
import LiveQuotes from '@/site/LiveQuotes'
import AccountTypes from '@/site/AccountTypes'
import type { HomeSection } from '@/site/content'
import { Card, CtaBand, Section, SectionTitle, siteContext, type SiteCtx } from '@/site/ui'

/** The hero's background treatment, per broker (themes.ts → decor). */
function Decor({ ctx }: { ctx: SiteCtx }) {
  const d = ctx.theme.decor
  if (d === 'plain') return null
  if (d === 'grid') {
    return (
      <div
        className="pointer-events-none absolute inset-0 opacity-[0.07]"
        style={{
          backgroundImage: 'linear-gradient(var(--site-accent) 1px, transparent 1px), linear-gradient(90deg, var(--site-accent) 1px, transparent 1px)',
          backgroundSize: '44px 44px',
        }}
      />
    )
  }
  if (d === 'gradient') {
    return (
      <div
        className="pointer-events-none absolute inset-0 opacity-20"
        style={{ background: 'linear-gradient(135deg, var(--site-accent) 0%, transparent 55%)' }}
      />
    )
  }
  return <div className="pointer-events-none absolute -right-40 -top-40 h-[520px] w-[520px] rounded-full opacity-15 blur-3xl" style={{ background: 'var(--site-accent)' }} />
}

function Hero({ ctx }: { ctx: SiteCtx }) {
  const { brand, theme: t, content: c } = ctx
  const copy = (centered: boolean) => (
    <div className={centered ? 'mx-auto max-w-3xl text-center' : ''}>
      <p className={`inline-flex px-3 py-1 text-xs font-semibold ${t.name === 'minimal' ? 'uppercase tracking-[0.25em]' : 'rounded-full'} ${t.eyebrow}`}>
        {c.heroEyebrow}
      </p>
      <h1 className={`mt-5 text-4xl leading-[1.05] tracking-tight sm:text-6xl ${t.name === 'minimal' ? 'font-light' : 'font-extrabold'} ${t.heroTitle}`}>
        {c.headline}
      </h1>
      <p className={`mt-5 text-lg leading-relaxed ${centered ? 'mx-auto max-w-2xl' : 'max-w-xl'} ${t.heroText}`}>{c.subheadline}</p>
      <div className={`mt-8 flex flex-wrap gap-3 ${centered ? 'justify-center' : ''}`}>
        <a href="/auth/register" className={`px-7 py-3.5 text-sm font-semibold shadow-sm ${t.button}`}>{c.primaryCta}</a>
        <a href="/auth/register" className={`px-7 py-3.5 text-sm font-semibold ${t.buttonGhost}`}>{c.secondaryCta}</a>
      </div>
      <p className={`mt-6 text-xs ${t.name === 'bold' ? 'text-white/70' : t.subtle}`}>{c.riskLine}</p>
    </div>
  )

  if (t.hero === 'split') {
    return (
      <section className={`relative overflow-hidden ${t.heroBg}`}>
        <Decor ctx={ctx} />
        <div className="relative mx-auto grid max-w-6xl items-center gap-12 px-4 py-16 sm:px-6 lg:grid-cols-2 lg:py-24">
          {copy(false)}
          <div>
            <LiveQuotes t={t} limit={6} tabs={false} />
            <p className={`mt-3 text-right text-xs ${t.name === 'bold' ? 'text-white/80' : t.subtle}`}>
              Live {brand.name} prices · <Link href="/markets" className={`font-semibold ${t.name === 'bold' ? 'text-white' : 'text-[var(--site-accent)]'}`}>All markets →</Link>
            </p>
          </div>
        </div>
      </section>
    )
  }
  if (t.hero === 'banner') {
    return (
      <section className={t.heroBg}>
        <div className="mx-auto max-w-6xl px-4 pb-10 pt-16 sm:px-6 lg:pt-24">{copy(false)}</div>
        <div className="mx-auto max-w-6xl px-4 pb-16 sm:px-6">
          <LiveQuotes t={t} limit={5} tabs={false} />
        </div>
      </section>
    )
  }
  return (
    <section className={`relative overflow-hidden ${t.heroBg}`}>
      <Decor ctx={ctx} />
      <div className="relative mx-auto max-w-6xl px-4 py-20 sm:px-6 lg:py-28">{copy(true)}</div>
    </section>
  )
}

function Block({ ctx, kind, muted }: { ctx: SiteCtx; kind: HomeSection; muted: boolean }) {
  const { theme: t, content: c } = ctx
  if (kind === 'why') {
    return (
      <Section t={t} muted={muted}>
        <SectionTitle t={t} title={c.whyTitle} intro={c.whyIntro} />
        <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {c.features.map((f) => (
            <Card key={f.title} t={t}>
              <div className="mb-4 h-1.5 w-10 rounded-full bg-[var(--site-accent)]" />
              <h3 className={`font-semibold ${t.heading}`}>{f.title}</h3>
              <p className={`mt-2 text-sm leading-relaxed ${t.body}`}>{f.text}</p>
            </Card>
          ))}
        </div>
      </Section>
    )
  }
  if (kind === 'accounts') {
    return (
      <Section t={t} muted={muted}>
        <SectionTitle t={t} title={c.accountsTitle} intro={c.accountsIntro} />
        <AccountTypes t={t} limit={3} />
        <p className="mt-6 text-sm">
          <Link href="/account-types" className="font-semibold text-[var(--site-accent)]">Compare all account types →</Link>
        </p>
      </Section>
    )
  }
  if (kind === 'steps') {
    return (
      <Section t={t} muted={muted}>
        <SectionTitle t={t} title={c.stepsTitle} />
        <ol className="grid gap-5 md:grid-cols-3">
          {c.steps.map(([title, text], i) => (
            <li key={title} className={`${t.card} ${t.radius} p-6`}>
              <span className="flex h-9 w-9 items-center justify-center rounded-full bg-[var(--site-accent)] text-sm font-bold text-white">{i + 1}</span>
              <h3 className={`mt-4 font-semibold ${t.heading}`}>{title}</h3>
              <p className={`mt-1 text-sm ${t.body}`}>{text}</p>
            </li>
          ))}
        </ol>
      </Section>
    )
  }
  // A split hero already shows prices; the markets block then adds the full table.
  return (
    <Section t={t} muted={muted}>
      <SectionTitle t={t} title={c.marketsTitle} intro={c.marketsIntro} />
      <LiveQuotes t={t} limit={10} />
    </Section>
  )
}

export default async function BrokerHome() {
  const ctx = await siteContext()
  return (
    <>
      <Hero ctx={ctx} />
      {ctx.content.homeOrder.map((kind, i) => (
        <Block key={kind} ctx={ctx} kind={kind} muted={i % 2 === 0} />
      ))}
      <CtaBand ctx={ctx} />
    </>
  )
}
