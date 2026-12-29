import type { Metadata } from 'next'
import { H2, PageHero, Prose, siteContext } from '@/site/ui'

export const metadata: Metadata = { title: 'Terms and conditions' }

export default async function TermsPage() {
  const { brand: b, theme: t } = await siteContext()
  const co = b.legalName
  return (
    <>
      <PageHero t={t} eyebrow="Legal" title="Terms and conditions" />
      <Prose t={t}>
        <p>
          These terms govern your use of the trading services provided by {co}
          {b.address ? `, ${b.address.replace(/\s*\n\s*/g, ', ')}` : ''} (“we”, “us”) under the {b.name} name. By opening an
          account you agree to them.
        </p>
        <H2 t={t}>1. Eligibility</H2>
        <p>You must be at least 18 years old and allowed to trade leveraged products where you live. You are responsible for complying with the laws that apply to you.</p>
        <H2 t={t}>2. Your account</H2>
        <p>Keep your login details private. You are responsible for all activity on your account. Information you give us must be accurate, and we may ask you to verify your identity before deposits, withdrawals or trading.</p>
        <H2 t={t}>3. Trading</H2>
        <p>Our products are contracts for difference (CFDs). You do not own the underlying asset. Prices, spreads, commissions, swaps and leverage are shown in the platform and may change with market conditions. Orders are executed at the price available when they reach us.</p>
        <H2 t={t}>4. Deposits and withdrawals</H2>
        <p>Funds must come from, and be returned to, accounts in your own name. Withdrawals may be held while we complete checks required by law or to prevent fraud.</p>
        <H2 t={t}>5. Bonuses and promotions</H2>
        <p>Promotions carry their own conditions, shown when you claim them. We may change or end a promotion at any time.</p>
        <H2 t={t}>6. Acceptable use</H2>
        <p>You must not abuse the platform, exploit pricing errors or latency, use automated tools that harm the service, or engage in fraud or money laundering. We may restrict or close accounts that break these terms and reverse trades made through abuse.</p>
        <H2 t={t}>7. Liability</H2>
        <p>We are not liable for losses caused by market movements, your own decisions, or events beyond our reasonable control such as internet or exchange outages. Nothing in these terms limits liability that cannot be limited by law.</p>
        <H2 t={t}>8. Changes</H2>
        <p>We may update these terms. Material changes will be notified by email or in the platform; continuing to use the service means you accept them.</p>
        <H2 t={t}>9. Contact</H2>
        <p>
          Questions about these terms:{' '}
          {b.supportEmail ? <a href={`mailto:${b.supportEmail}`} className="font-semibold text-[var(--site-accent)]">{b.supportEmail}</a> : 'please contact us from the Contact page.'}
        </p>
      </Prose>
    </>
  )
}
