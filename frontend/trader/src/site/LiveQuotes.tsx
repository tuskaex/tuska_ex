'use client'

import { useEffect, useMemo, useRef, useState } from 'react'
import type { Theme } from './themes'

type Quote = { symbol: string; name: string; segment: string; bid: number; ask: number }

const SEGMENT_LABEL: Record<string, string> = {
  // House rule: the site never says "forex".
  forex: 'Currencies', fx: 'Currencies', metals: 'Metals', commodities: 'Commodities', energies: 'Energies',
  indices: 'Indices', crypto: 'Crypto', stocks: 'Stocks',
}
const label = (s: string) => SEGMENT_LABEL[s] ?? s.charAt(0).toUpperCase() + s.slice(1)

function fmt(n: number) {
  const d = n >= 1000 ? 2 : n >= 10 ? 3 : 5
  return n.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d })
}

/** Live bid/ask from the broker's own pricing (/api/v1/public/site/quotes). */
export default function LiveQuotes({ t, limit, tabs = true }: { t: Theme; limit?: number; tabs?: boolean }) {
  const [quotes, setQuotes] = useState<Quote[] | null>(null)
  const [segment, setSegment] = useState<string>('all')
  const prev = useRef<Record<string, number>>({})
  const [moves, setMoves] = useState<Record<string, 1 | -1>>({})

  useEffect(() => {
    let alive = true
    const load = async () => {
      try {
        const res = await fetch('/api/v1/public/site/quotes', { cache: 'no-store' })
        if (!res.ok) throw new Error(String(res.status))
        const data = (await res.json()) as { items: Quote[] }
        if (!alive) return
        const m: Record<string, 1 | -1> = {}
        for (const q of data.items) {
          const p = prev.current[q.symbol]
          if (p !== undefined && p !== q.bid) m[q.symbol] = q.bid > p ? 1 : -1
          prev.current[q.symbol] = q.bid
        }
        setMoves(m)
        setQuotes(data.items)
      } catch {
        if (alive) setQuotes((q) => q ?? [])
      }
    }
    void load()
    const t = setInterval(load, 3000)
    return () => { alive = false; clearInterval(t) }
  }, [])

  const segments = useMemo(() => Array.from(new Set((quotes ?? []).map((q) => q.segment))), [quotes])
  const shown = useMemo(() => {
    const list = (quotes ?? []).filter((q) => segment === 'all' || q.segment === segment)
    return limit ? list.slice(0, limit) : list
  }, [quotes, segment, limit])

  return (
    <div className={`overflow-hidden ${t.radius} ${t.table}`}>
      {tabs && segments.length > 1 && (
        <div className={`flex gap-1 overflow-x-auto border-b p-2 ${t.tableRow}`}>
          {['all', ...segments].map((s) => (
            <button
              key={s}
              type="button"
              onClick={() => setSegment(s)}
              className={`whitespace-nowrap rounded-full px-3.5 py-1.5 text-xs font-semibold ${segment === s ? 'bg-[var(--site-accent)] text-white' : `${t.subtle} hover:opacity-80`}`}
            >
              {s === 'all' ? 'All' : label(s)}
            </button>
          ))}
        </div>
      )}
      <table className="w-full text-sm">
        <thead>
          <tr className={`text-left text-xs uppercase tracking-wide ${t.tableHead}`}>
            <th className="px-4 py-3 font-medium">Instrument</th>
            <th className="px-4 py-3 text-right font-medium">Sell</th>
            <th className="px-4 py-3 text-right font-medium">Buy</th>
            <th className="hidden px-4 py-3 text-right font-medium sm:table-cell">Spread</th>
          </tr>
        </thead>
        <tbody>
          {quotes === null && (
            <tr><td colSpan={4} className={`px-4 py-10 text-center ${t.subtle}`}>Loading live prices…</td></tr>
          )}
          {quotes !== null && shown.length === 0 && (
            <tr><td colSpan={4} className={`px-4 py-10 text-center ${t.subtle}`}>Prices are unavailable right now.</td></tr>
          )}
          {shown.map((q) => (
            <tr key={q.symbol} className={`border-t ${t.tableRow}`}>
              <td className="px-4 py-3">
                <div className="font-semibold">{q.symbol}</div>
                <div className={`text-xs ${t.subtle}`}>{q.name !== q.symbol ? q.name : label(q.segment)}</div>
              </td>
              <td className={`px-4 py-3 text-right font-mono tabular-nums ${moves[q.symbol] === 1 ? 'text-emerald-600' : moves[q.symbol] === -1 ? 'text-rose-600' : ''}`}>{fmt(q.bid)}</td>
              <td className={`px-4 py-3 text-right font-mono tabular-nums ${moves[q.symbol] === 1 ? 'text-emerald-600' : moves[q.symbol] === -1 ? 'text-rose-600' : ''}`}>{fmt(q.ask)}</td>
              <td className={`hidden px-4 py-3 text-right font-mono tabular-nums sm:table-cell ${t.subtle}`}>{fmt(q.ask - q.bid)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
