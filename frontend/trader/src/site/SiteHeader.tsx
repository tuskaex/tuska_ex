'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useState } from 'react'
import type { SiteBrand } from '@/lib/siteBrand'
import type { Theme } from './themes'

const NAV = [
  { href: '/markets', label: 'Markets' },
  { href: '/account-types', label: 'Accounts' },
  { href: '/platforms', label: 'Platforms' },
  { href: '/about', label: 'About' },
  { href: '/contact', label: 'Contact' },
]

export function Wordmark({ brand, className }: { brand: SiteBrand; className: string }) {
  if (brand.logoUrl) {
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={brand.logoUrl} alt={brand.name} className="h-9 w-auto max-w-[180px] object-contain" />
  }
  return <span className={`text-xl font-bold tracking-tight ${className}`}>{brand.name}</span>
}

// A desktop monitor: the link is the Windows terminal, not a generic download.
function DesktopIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="2" y="3" width="20" height="14" rx="2" />
      <path d="M8 21h8M12 17v4" />
    </svg>
  )
}

export default function SiteHeader({ brand, t, cta }: { brand: SiteBrand; t: Theme; cta: string }) {
  const pathname = usePathname()
  const [open, setOpen] = useState(false)
  const active = (href: string) => pathname === href || pathname === `/site${href}`

  return (
    <header className={`sticky top-0 z-40 ${t.header}`}>
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
        <Link href="/" aria-label={`${brand.name} home`} className="flex items-center">
          <Wordmark brand={brand} className={t.wordmark} />
        </Link>

        <nav className="hidden items-center gap-7 md:flex">
          {NAV.map((n) => (
            <Link
              key={n.href}
              href={n.href}
              className={`text-sm font-medium transition-colors ${active(n.href) ? '!text-[var(--site-accent)]' : ''} ${t.navLink}`}
            >
              {n.label}
            </Link>
          ))}
        </nav>

        <div className="hidden items-center gap-5 md:flex">
          {brand.code && (
            <a
              href="/download/terminal"
              title="Download the desktop terminal for Windows"
              aria-label="Download the desktop terminal for Windows"
              className={`inline-flex items-center ${t.navLink}`}
            >
              <DesktopIcon />
            </a>
          )}
          <a href="/auth/login" className={`text-sm font-medium ${t.navLink}`}>Log in</a>
          <a href="/auth/register" className={`px-5 py-2 text-sm font-semibold shadow-sm ${t.button}`}>{cta}</a>
        </div>

        <button
          type="button"
          aria-label="Menu"
          aria-expanded={open}
          onClick={() => setOpen((v) => !v)}
          className={`rounded-md p-2 md:hidden ${t.wordmark}`}
        >
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
            {open ? <path d="M6 6l12 12M18 6L6 18" /> : <path d="M4 7h16M4 12h16M4 17h16" />}
          </svg>
        </button>
      </div>

      {open && (
        <div className={`px-4 pb-4 md:hidden ${t.header}`}>
          {NAV.map((n) => (
            <Link key={n.href} href={n.href} onClick={() => setOpen(false)} className={`block py-3 text-sm font-medium ${t.navLink}`}>
              {n.label}
            </Link>
          ))}
          {brand.code && (
            <a href="/download/terminal" className={`flex items-center gap-2 py-3 text-sm font-medium ${t.navLink}`}>
              <DesktopIcon />
              Download for Windows
            </a>
          )}
          <div className="mt-2 flex gap-3">
            <a
              href="/auth/login"
              className={`flex-1 border py-2 text-center text-sm font-medium ${t.name === 'dark' || t.name === 'corporate' ? 'border-white/20 text-white' : 'border-slate-300 text-slate-700'} ${t.name === 'minimal' ? 'rounded-none' : 'rounded-full'}`}
            >
              Log in
            </a>
            <a href="/auth/register" className={`flex-1 py-2 text-center text-sm font-semibold ${t.button}`}>{cta}</a>
          </div>
        </div>
      )}
    </header>
  )
}
