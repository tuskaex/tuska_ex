import Link from 'next/link'
import type { SiteBrand } from '@/lib/siteBrand'
import type { Theme } from './themes'
import { Wordmark } from './SiteHeader'
import { whatsappHref } from './contact'

export default function SiteFooter({ brand, t, tagline }: { brand: SiteBrand; t: Theme; tagline: string }) {
  const year = new Date().getFullYear()
  return (
    <footer className={t.footer}>
      <div className="mx-auto grid max-w-6xl gap-10 px-4 py-14 sm:px-6 md:grid-cols-4">
        <div className="md:col-span-2">
          <Wordmark brand={brand} className="text-white" />
          <p className="mt-4 max-w-sm text-sm leading-relaxed">{tagline}</p>
          <div className="mt-5 space-y-1 text-sm">
            {brand.supportEmail && (
              <p><a href={`mailto:${brand.supportEmail}`} className="hover:text-white">{brand.supportEmail}</a></p>
            )}
            {brand.supportPhone && (
              <p><a href={whatsappHref(brand.supportPhone)} className="hover:text-white">{brand.supportPhone}</a></p>
            )}
            {brand.address && <p className="whitespace-pre-line">{brand.address}</p>}
          </div>
        </div>
        <div>
          <p className="text-sm font-semibold text-white">Trading</p>
          <ul className="mt-4 space-y-2 text-sm">
            <li><Link href="/markets" className="hover:text-white">Markets</Link></li>
            <li><Link href="/account-types" className="hover:text-white">Account types</Link></li>
            <li><Link href="/platforms" className="hover:text-white">Platforms</Link></li>
            <li><a href="/auth/register" className="hover:text-white">Open account</a></li>
            {brand.code && <li><a href="/download/terminal" className="hover:text-white">Desktop terminal (Windows)</a></li>}
          </ul>
        </div>
        <div>
          <p className="text-sm font-semibold text-white">Company</p>
          <ul className="mt-4 space-y-2 text-sm">
            <li><Link href="/about" className="hover:text-white">About</Link></li>
            <li><Link href="/contact" className="hover:text-white">Contact</Link></li>
            <li><Link href="/terms" className="hover:text-white">Terms</Link></li>
            <li><Link href="/privacy" className="hover:text-white">Privacy</Link></li>
            <li><Link href="/risk" className="hover:text-white">Risk disclosure</Link></li>
          </ul>
        </div>
      </div>
      <div className="border-t border-white/10">
        <div className="mx-auto max-w-6xl space-y-3 px-4 py-6 text-xs leading-relaxed sm:px-6">
          <p>
            <span className="font-semibold text-white/80">Risk warning:</span> CFDs are complex instruments and come
            with a high risk of losing money rapidly due to leverage. You should consider whether you understand how
            CFDs work and whether you can afford to take the high risk of losing your money. Past performance is not a
            reliable indicator of future results.
          </p>
          <p>© {year} {brand.legalName}. All rights reserved.</p>
        </div>
      </div>
    </footer>
  )
}
