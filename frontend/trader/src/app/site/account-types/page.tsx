import type { Metadata } from 'next'
import AccountTypes from '@/site/AccountTypes'
import { CtaBand, PageHero, Section, SectionTitle, siteContext } from '@/site/ui'

export const metadata: Metadata = { title: 'Account types' }

const FAQ = [
  ['Can I open more than one account?', 'Yes. You can hold several trading accounts of different types under one login and move funds between them.'],
  ['What is a cent account?', 'A cent account shows its balance in US cents and trades cent lots (1.00 cent lot = 0.01 standard lot), so you can trade very small sizes while you learn.'],
  ['Is there a demo account?', 'Yes. A free demo account with virtual funds lets you practise on live prices before trading real money.'],
  ['What is a swap-free account?', 'A swap-free account carries no overnight swap charges, for traders who cannot pay or receive interest.'],
]

export default async function AccountTypesPage() {
  const ctx = await siteContext()
  const { theme: t, content: c } = ctx
  return (
    <>
      <PageHero t={t} eyebrow="Accounts" title={c.accountsPageTitle} intro={c.accountsPageIntro} />
      <Section t={t}>
        <AccountTypes t={t} />
      </Section>
      <Section t={t} muted>
        <SectionTitle t={t} title="Questions" />
        <div className={`divide-y ${t.card} ${t.radius} ${t.name === 'dark' ? 'divide-white/10' : 'divide-slate-200'}`}>
          {FAQ.map(([q, a]) => (
            <details key={q} className="p-5">
              <summary className={`cursor-pointer list-none font-semibold ${t.heading}`}>{q}</summary>
              <p className={`mt-2 text-sm leading-relaxed ${t.body}`}>{a}</p>
            </details>
          ))}
        </div>
      </Section>
      <CtaBand ctx={ctx} />
    </>
  )
}
