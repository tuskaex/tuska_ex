import type { Metadata } from 'next'
import { H2, PageHero, Prose, siteContext } from '@/site/ui'

export const metadata: Metadata = { title: 'Privacy policy' }

export default async function PrivacyPage() {
  const { brand: b, theme: t } = await siteContext()
  return (
    <>
      <PageHero t={t} eyebrow="Legal" title="Privacy policy" />
      <Prose t={t}>
        <p>{b.legalName} (“we”) operates {b.name}. This policy explains what personal data we collect, why, and your rights.</p>
        <H2 t={t}>What we collect</H2>
        <p>Identity and contact details you give us when you register; verification documents; payment and transaction records; trading activity; and technical data such as IP address, device and browser information.</p>
        <H2 t={t}>Why we use it</H2>
        <p>To open and run your account, execute your trades, process payments, verify your identity and meet anti-money-laundering obligations, prevent fraud, provide support, and — with your consent where required — send you product updates.</p>
        <H2 t={t}>Sharing</H2>
        <p>We share data only with service providers that help us run the service (such as payment processors, identity verification and hosting providers), and with authorities where the law requires it. We do not sell your personal data.</p>
        <H2 t={t}>Retention</H2>
        <p>We keep your data for as long as your account is open and afterwards for the period the law requires for financial records.</p>
        <H2 t={t}>Your rights</H2>
        <p>You can ask for a copy of your data, ask us to correct it, or ask us to delete it where we are not legally required to keep it. You can opt out of marketing at any time.</p>
        <H2 t={t}>Contact</H2>
        <p>
          Privacy questions and requests:{' '}
          {b.supportEmail ? <a href={`mailto:${b.supportEmail}`} className="font-semibold text-[var(--site-accent)]">{b.supportEmail}</a> : 'please contact us from the Contact page.'}
        </p>
      </Prose>
    </>
  )
}
