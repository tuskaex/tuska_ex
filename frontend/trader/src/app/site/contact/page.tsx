import type { Metadata } from 'next'
import { PageHero, Section, siteContext } from '@/site/ui'
import { whatsappHref } from '@/site/contact'

export const metadata: Metadata = { title: 'Contact' }

export default async function ContactPage() {
  const { brand, theme: t, content: c } = await siteContext()
  const cards = [
    brand.supportEmail && { title: 'Email', value: brand.supportEmail, href: `mailto:${brand.supportEmail}`, note: 'We reply to every message.' },
    brand.supportPhone && { title: 'Phone & WhatsApp', value: brand.supportPhone, href: whatsappHref(brand.supportPhone), note: 'Chat with our team.' },
    { title: 'Client area', value: 'Open a support ticket', href: '/auth/login', note: 'Logged-in clients can raise a ticket from the Support page.' },
  ].filter(Boolean) as { title: string; value: string; href: string; note: string }[]

  return (
    <>
      <PageHero t={t} eyebrow="Contact" title={c.contactTitle} intro={c.contactIntro} />
      <Section t={t}>
        <div className="grid gap-5 md:grid-cols-3">
          {cards.map((card) => (
            <a key={card.title} href={card.href} className={`${t.card} ${t.radius} p-6 transition-shadow hover:shadow-md`}>
              <p className="text-xs font-semibold uppercase tracking-wide text-[var(--site-accent)]">{card.title}</p>
              <p className={`mt-2 break-words text-lg font-semibold ${t.heading}`}>{card.value}</p>
              <p className={`mt-1 text-sm ${t.subtle}`}>{card.note}</p>
            </a>
          ))}
        </div>
        {brand.address && (
          <div className={`mt-8 ${t.card} ${t.radius} p-6`}>
            <p className={`text-xs font-semibold uppercase tracking-wide ${t.subtle}`}>Registered office</p>
            <p className={`mt-2 font-semibold ${t.heading}`}>{brand.legalName}</p>
            <p className={`mt-1 whitespace-pre-line text-sm ${t.body}`}>{brand.address}</p>
          </div>
        )}
      </Section>
    </>
  )
}
