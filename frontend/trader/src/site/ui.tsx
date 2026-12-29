import { notFound } from 'next/navigation'
import { getSiteBrand } from '@/lib/siteBrandServer'
import type { SiteBrand } from '@/lib/siteBrand'
import { buildContent, type SiteContent } from './content'
import { themeFor, type Theme } from './themes'

export type SiteCtx = { brand: SiteBrand; theme: Theme; content: SiteContent }

/** This broker's brand, design and copy; 404 when there is no broker site. */
export async function siteContext(): Promise<SiteCtx> {
  const brand = await getSiteBrand()
  if (!brand) notFound()
  return { brand, theme: themeFor(brand.template, brand.seed), content: buildContent(brand) }
}

export function PageHero({ t, eyebrow, title, intro }: { t: Theme; eyebrow: string; title: string; intro?: string }) {
  // These designs put the page hero on a dark / accent background.
  const onAccent = t.name === 'bold' || t.name === 'corporate'
  return (
    <section className={t.pageHero}>
      <div className={`mx-auto max-w-6xl px-4 py-14 sm:px-6 sm:py-20 ${t.name === 'minimal' ? 'text-center' : ''}`}>
        <p className={`text-xs font-semibold uppercase tracking-[0.2em] ${onAccent ? 'text-white/80' : 'text-[var(--site-accent)]'}`}>{eyebrow}</p>
        <h1 className={`mt-3 text-3xl font-extrabold tracking-tight sm:text-5xl ${t.name === 'minimal' ? 'mx-auto max-w-3xl font-light' : 'max-w-3xl'} ${onAccent ? 'text-white' : t.heading}`}>{title}</h1>
        {intro && <p className={`mt-4 max-w-2xl text-base leading-relaxed sm:text-lg ${t.name === 'minimal' ? 'mx-auto' : ''} ${onAccent ? 'text-white/85' : t.body}`}>{intro}</p>}
      </div>
    </section>
  )
}

export function Section({ t, children, muted = false }: { t: Theme; children: React.ReactNode; muted?: boolean }) {
  return (
    <section className={muted ? t.sectionMuted : t.section}>
      <div className="mx-auto max-w-6xl px-4 py-16 sm:px-6 sm:py-20">{children}</div>
    </section>
  )
}

export function SectionTitle({ t, title, intro }: { t: Theme; title: string; intro?: string }) {
  return (
    <div className={`mb-10 max-w-2xl ${t.name === 'minimal' ? 'mx-auto text-center' : ''}`}>
      <h2 className={`text-2xl tracking-tight sm:text-3xl ${t.name === 'minimal' ? 'font-light' : 'font-bold'} ${t.heading}`}>{title}</h2>
      {intro && <p className={`mt-3 ${t.body}`}>{intro}</p>}
    </div>
  )
}

export function CtaBand({ ctx }: { ctx: SiteCtx }) {
  const { theme: t, content: c } = ctx
  const band = t.name === 'bold' ? 'bg-gray-900' : t.name === 'minimal' ? 'bg-stone-900' : 'bg-[var(--site-accent)]'
  return (
    <section className={band}>
      <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-6 px-4 py-14 sm:px-6 md:flex-row md:items-center">
        <div>
          <h2 className="text-2xl font-bold text-white sm:text-3xl">{c.ctaTitle}</h2>
          <p className="mt-2 text-white/80">{c.ctaText}</p>
        </div>
        <div className="flex gap-3">
          <a href="/auth/register" className={`bg-white px-6 py-3 text-sm font-semibold text-slate-900 hover:bg-slate-100 ${t.name === 'minimal' ? 'rounded-none' : 'rounded-full'}`}>{c.primaryCta}</a>
          <a href="/auth/login" className={`border border-white/60 px-6 py-3 text-sm font-semibold text-white hover:bg-white/10 ${t.name === 'minimal' ? 'rounded-none' : 'rounded-full'}`}>Log in</a>
        </div>
      </div>
    </section>
  )
}

/** Plain prose block for the legal pages. */
export function Prose({ t, children }: { t: Theme; children: React.ReactNode }) {
  return <div className={`mx-auto max-w-3xl space-y-6 px-4 py-14 text-[15px] leading-relaxed sm:px-6 ${t.body}`}>{children}</div>
}

export function H2({ t, children }: { t: Theme; children: React.ReactNode }) {
  return <h2 className={`pt-2 text-lg font-bold ${t.heading}`}>{children}</h2>
}

export function Card({ t, children, className = '' }: { t: Theme; children: React.ReactNode; className?: string }) {
  return <div className={`${t.card} ${t.radius} p-6 ${className}`}>{children}</div>
}
