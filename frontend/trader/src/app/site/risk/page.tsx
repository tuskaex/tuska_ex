import type { Metadata } from 'next'
import { H2, PageHero, Prose, siteContext } from '@/site/ui'

export const metadata: Metadata = { title: 'Risk disclosure' }

export default async function RiskPage() {
  const { brand: b, theme: t } = await siteContext()
  return (
    <>
      <PageHero t={t} eyebrow="Legal" title="Risk disclosure" />
      <Prose t={t}>
        <p className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-900">
          CFDs are complex instruments and come with a high risk of losing money rapidly due to leverage. Only trade with
          money you can afford to lose.
        </p>
        <H2 t={t}>Leverage</H2>
        <p>Leverage lets you open positions larger than your deposit. It magnifies gains and losses alike: a small price move against you can wipe out your margin.</p>
        <H2 t={t}>Margin calls and stop-out</H2>
        <p>If your equity falls below the required margin, you may receive a margin call and your positions may be closed automatically at the stop-out level, possibly at a loss.</p>
        <H2 t={t}>Volatility and gaps</H2>
        <p>Prices can move sharply, especially around news or when markets open. Orders, including stop losses, may be filled at a worse price than requested.</p>
        <H2 t={t}>Costs</H2>
        <p>Spreads, commissions and overnight swaps reduce your returns. All costs are shown in the platform before you trade.</p>
        <H2 t={t}>No advice</H2>
        <p>{b.name} provides execution only. Nothing on this site or the platform is investment advice. Consider your experience, objectives and financial situation, and seek independent advice if unsure.</p>
        <H2 t={t}>Past performance</H2>
        <p>Past performance, including the results of strategies you copy, is not a reliable indicator of future results.</p>
      </Prose>
    </>
  )
}
