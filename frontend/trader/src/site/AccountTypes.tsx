'use client'

import { useEffect, useState } from 'react'
import type { Theme } from './themes'

type AccountType = {
  name: string
  description: string
  is_cent: boolean
  minimum_deposit: number
  max_leverage: number
  spread_markup: number
  commission_per_lot: number
  commission_pct: number | null
  swap_free: boolean
}

function commission(a: AccountType): string {
  if (a.commission_pct && a.commission_pct > 0) return `${+(a.commission_pct * 100).toFixed(4)}% per trade`
  if (a.commission_per_lot > 0) return `$${a.commission_per_lot} per lot`
  return 'No commission'
}

/** The broker's live account types (/api/v1/public/site/account-types). */
export default function AccountTypes({ t, limit, cta = 'Open' }: { t: Theme; limit?: number; cta?: string }) {
  const [items, setItems] = useState<AccountType[] | null>(null)

  useEffect(() => {
    let alive = true
    fetch('/api/v1/public/site/account-types', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : { items: [] }))
      .then((d: { items: AccountType[] }) => { if (alive) setItems(d.items ?? []) })
      .catch(() => { if (alive) setItems([]) })
    return () => { alive = false }
  }, [])

  if (items === null) {
    return <div className={`py-12 text-center text-sm ${t.subtle}`}>Loading account types…</div>
  }
  if (items.length === 0) {
    return <div className={`py-12 text-center text-sm ${t.subtle}`}>Account types will be listed here soon.</div>
  }
  const shown = limit ? items.slice(0, limit) : items
  return (
    <div className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
      {shown.map((a, i) => (
        <div
          key={a.name}
          className={`flex flex-col p-6 ${t.radius} ${i === 1 && shown.length > 1 ? t.cardFeatured : t.card}`}
        >
          <div className="flex items-center justify-between gap-2">
            <h3 className={`text-lg font-bold ${t.heading}`}>{a.name}</h3>
            <div className="flex gap-1.5">
              {a.is_cent && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-700">Cent</span>}
              {a.swap_free && <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">Swap-free</span>}
            </div>
          </div>
          {a.description && <p className={`mt-2 text-sm ${t.subtle}`}>{a.description}</p>}
          <div className="mt-5">
            <span className={`text-3xl font-extrabold ${t.heading}`}>${a.minimum_deposit.toLocaleString('en-US')}</span>
            <span className={`ml-1 text-sm ${t.subtle}`}>minimum deposit</span>
          </div>
          <ul className={`mt-5 flex-1 space-y-2.5 text-sm ${t.body}`}>
            <li className="flex justify-between"><span className={t.subtle}>Leverage</span><span className="font-semibold">up to 1:{a.max_leverage}</span></li>
            <li className="flex justify-between"><span className={t.subtle}>Commission</span><span className="font-semibold">{commission(a)}</span></li>
            <li className="flex justify-between"><span className={t.subtle}>Lots</span><span className="font-semibold">{a.is_cent ? 'Cent lots (1.00 = 0.01)' : 'Standard'}</span></li>
            <li className="flex justify-between"><span className={t.subtle}>Overnight swap</span><span className="font-semibold">{a.swap_free ? 'None' : 'Applies'}</span></li>
          </ul>
          <a href="/auth/register" className={`mt-6 py-2.5 text-center text-sm font-semibold ${t.button}`}>
            {cta} {a.name}
          </a>
        </div>
      ))}
    </div>
  )
}
