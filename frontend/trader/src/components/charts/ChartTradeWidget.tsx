'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import toast from 'react-hot-toast';
import { useTradingStore } from '@/stores/tradingStore';
import { sounds } from '@/lib/sounds';

// Where the trader last dropped the widget (px from the chart's top-left).
const POS_KEY = 'tx.chartTradeWidget.pos';
const DEFAULT_POS = { x: 8, y: 92 };

type Pos = { x: number; y: number };

function loadPos(): Pos {
  try {
    const p = JSON.parse(localStorage.getItem(POS_KEY) || 'null');
    if (p && Number.isFinite(p.x) && Number.isFinite(p.y)) return { x: p.x, y: p.y };
  } catch { /* storage blocked or bad JSON */ }
  return DEFAULT_POS;
}

function savePos(p: Pos | null) {
  try {
    if (p) localStorage.setItem(POS_KEY, JSON.stringify(p));
    else localStorage.removeItem(POS_KEY);
  } catch { /* ignore */ }
}

/**
 * Wraps the quick-trade buttons so the trader can drag them anywhere on the
 * chart by the grip on the left. The position is kept inside the chart area
 * and remembered in this browser; double-clicking the grip resets it.
 */
export function DraggableChartTradeWidget() {
  const boxRef = useRef<HTMLDivElement>(null);
  const drag = useRef<{ dx: number; dy: number; id: number } | null>(null);
  const [pos, setPos] = useState<Pos>(DEFAULT_POS);
  const [dragging, setDragging] = useState(false);

  // Keep the widget fully inside its chart container.
  const clamp = useCallback((p: Pos): Pos => {
    const box = boxRef.current;
    const parent = box?.offsetParent as HTMLElement | null;
    if (!box || !parent) return p;
    const maxX = Math.max(0, parent.clientWidth - box.offsetWidth);
    const maxY = Math.max(0, parent.clientHeight - box.offsetHeight);
    return { x: Math.min(Math.max(0, p.x), maxX), y: Math.min(Math.max(0, p.y), maxY) };
  }, []);

  useEffect(() => {
    setPos(clamp(loadPos()));
    const box = boxRef.current;
    const parent = box?.offsetParent as HTMLElement | null;
    if (!parent || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => setPos((p) => clamp(p)));
    ro.observe(parent);
    return () => ro.disconnect();
  }, [clamp]);

  const onPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { dx: e.clientX - pos.x, dy: e.clientY - pos.y, id: e.pointerId };
    setDragging(true);
  };

  const onPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d || d.id !== e.pointerId) return;
    setPos(clamp({ x: e.clientX - d.dx, y: e.clientY - d.dy }));
  };

  const endDrag = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!drag.current || drag.current.id !== e.pointerId) return;
    drag.current = null;
    setDragging(false);
    setPos((p) => {
      savePos(p);
      return p;
    });
  };

  const reset = () => {
    savePos(null);
    setPos(clamp(DEFAULT_POS));
  };

  return (
    <div
      ref={boxRef}
      className="absolute z-30 flex items-stretch gap-1"
      style={{ left: pos.x, top: pos.y }}
    >
      <div
        role="button"
        tabIndex={0}
        aria-label="Move the trade buttons (double-click to reset)"
        title="Drag to move · double-click to reset"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={endDrag}
        onPointerCancel={endDrag}
        onDoubleClick={reset}
        onKeyDown={(e) => {
          const step = e.shiftKey ? 20 : 5;
          const moves: Record<string, Pos> = {
            ArrowLeft: { x: -step, y: 0 }, ArrowRight: { x: step, y: 0 },
            ArrowUp: { x: 0, y: -step }, ArrowDown: { x: 0, y: step },
          };
          const m = moves[e.key];
          if (!m) return;
          e.preventDefault();
          setPos((p) => {
            const n = clamp({ x: p.x + m.x, y: p.y + m.y });
            savePos(n);
            return n;
          });
        }}
        className={`flex w-4 items-center justify-center rounded-md bg-black/50 text-white/70 hover:bg-black/70 hover:text-white touch-none select-none ${dragging ? 'cursor-grabbing bg-black/70 text-white' : 'cursor-grab'}`}
      >
        <svg width="8" height="14" viewBox="0 0 8 14" fill="currentColor" aria-hidden="true">
          <circle cx="2" cy="2" r="1.2" /><circle cx="6" cy="2" r="1.2" />
          <circle cx="2" cy="7" r="1.2" /><circle cx="6" cy="7" r="1.2" />
          <circle cx="2" cy="12" r="1.2" /><circle cx="6" cy="12" r="1.2" />
        </svg>
      </div>
      <ChartTradeWidget />
      {/* While dragging, cover the page so the chart's iframe can't swallow
          the pointer moves (the move would otherwise stall over the chart). */}
      {dragging && <div className="fixed inset-0 z-[60] cursor-grabbing" aria-hidden="true" />}
    </div>
  );
}

/**
 * On-chart quick-trade widget (like the reference platform's chart buy/sell):
 * live SELL (bid, red) and BUY (ask, blue) prices with the spread between them,
 * plus a small lot input. Clicking places a MARKET order on the active account
 * for the charted symbol via the shared store action — the resulting position
 * then shows on the chart (pill + lines) and keeps showing until closed.
 */
export function ChartTradeWidget() {
  const selectedSymbol = useTradingStore((s) => s.selectedSymbol);
  const sym = (selectedSymbol ?? 'EURUSD').toUpperCase();
  const tick = useTradingStore((s) => s.prices[sym]);
  const activeAccount = useTradingStore((s) => s.activeAccount);
  const placeOrder = useTradingStore((s) => s.placeOrder);
  const instruments = useTradingStore((s) => s.instruments);

  const [lots, setLots] = useState(0.01);
  const [busy, setBusy] = useState(false);

  const inst = instruments.find((i) => String(i.symbol).toUpperCase() === sym);
  const digits = inst?.digits ?? (sym.endsWith('JPY') ? 3 : sym.includes('USD') && !/^[A-Z]{6}$/.test(sym) ? 2 : 5);

  const bid = tick?.bid;
  const ask = tick?.ask;

  const fmt = (v?: number) => (v == null || !Number.isFinite(v) ? '—' : v.toFixed(digits));

  const trade = async (side: 'buy' | 'sell') => {
    if (busy) return;
    if (!activeAccount?.id) {
      toast.error('Select an account first');
      return;
    }
    const lot = Math.max(0.01, Number(lots) || 0.01);
    // Fire the click sound BEFORE the request, like the order panel does — the
    // tap should feel synchronous instead of waiting on the server round-trip.
    // (The success toast still waits for the API, so a rejected order never
    // shows a fake confirmation.)
    sounds.orderPlaced();
    setBusy(true);
    try {
      await placeOrder({ account_id: activeAccount.id, symbol: sym, side, order_type: 'market', lots: lot });
      toast.success(`${side.toUpperCase()} ${lot} ${sym} @ ${fmt(side === 'buy' ? ask : bid)}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Order failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="pointer-events-auto flex items-stretch gap-1 select-none">
      <button
        type="button"
        disabled={busy || bid == null}
        onClick={() => trade('sell')}
        className="flex flex-col items-center justify-center rounded-md bg-rose-500 hover:bg-rose-400 px-3 py-1 text-white shadow-lg disabled:opacity-60 transition-colors"
        title="Sell at market"
      >
        <span className="text-sm font-extrabold leading-none">{fmt(bid)}</span>
        <span className="text-[10px] font-bold tracking-wider">SELL</span>
      </button>

      {/* Lot input sits between SELL and BUY (typing only — no stepper arrows). */}
      <input
        type="number"
        inputMode="decimal"
        step="0.01"
        min="0.01"
        value={lots}
        onChange={(e) => setLots(Math.max(0.01, Number(e.target.value) || 0.01))}
        className="w-16 self-stretch rounded-md bg-black/60 text-white text-xs px-1 text-center border border-white/20 focus:outline-none focus:border-white/50 [appearance:textfield] [&::-webkit-outer-spin-button]:appearance-none [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-inner-spin-button]:m-0"
        title="Lot size"
        aria-label="Lot size"
      />

      <button
        type="button"
        disabled={busy || ask == null}
        onClick={() => trade('buy')}
        className="flex flex-col items-center justify-center rounded-md bg-blue-600 hover:bg-blue-500 px-3 py-1 text-white shadow-lg disabled:opacity-60 transition-colors"
        title="Buy at market"
      >
        <span className="text-sm font-extrabold leading-none">{fmt(ask)}</span>
        <span className="text-[10px] font-bold tracking-wider">BUY</span>
      </button>
    </div>
  );
}
