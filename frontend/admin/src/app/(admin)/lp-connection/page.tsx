'use client';

import { useCallback, useEffect, useState } from 'react';
import toast from 'react-hot-toast';
import { AlertTriangle, CheckCircle2, Loader2, PlugZap, RefreshCw, Server } from 'lucide-react';
import { adminApi } from '@/lib/api';
import { formatDateTime } from '@/lib/formatters';

/** One LP from admin GET /lp-connections. LPs are added on the server by the
 *  technical team; this page only chooses which one is active. */
interface LPItem {
  id: string;
  name: string;
  provider_label: string;
  is_active: boolean;
  activated_at: string | null;
  pricing: { enabled: boolean; sender_comp_id: string; host: string };
  trading: { enabled: boolean; sender_comp_id: string; host: string };
  live: { running: boolean; pricing_logged_on: boolean; trading_logged_on: boolean; symbols_live: number; error: string };
}

interface ListResponse {
  items: LPItem[];
  active_id: string | null;
  open_hedged_positions: number;
  hub: { reporting: boolean; active_lp: { id: string; name: string } | null; config_source: string | null; config_error: string };
}

function Dot({ on, label }: { on: boolean; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xxs text-text-secondary">
      <span className={`w-2 h-2 rounded-full ${on ? 'bg-success' : 'bg-text-tertiary/50'}`} />
      {label}
    </span>
  );
}

const sessionLine = (s: LPItem['pricing']) => (s.enabled ? `${s.sender_comp_id} @ ${s.host}` : 'off');

export default function LPConnectionPage() {
  const [data, setData] = useState<ListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState('');
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (quiet = false) => {
    if (!quiet) setLoading(true);
    try {
      const res = await adminApi.get<ListResponse>('/lp-connections');
      setData(res);
      setError(null);
      // Pre-select the active LP the first time (keep the admin's choice after that).
      setSelected((cur) => (cur && res.items.some((i) => i.id === cur) ? cur : res.active_id || res.items[0]?.id || ''));
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Failed to load');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);
  // The price feed and the trading hub switch within ~10 s: keep the live status fresh while the page is open.
  useEffect(() => {
    const t = setInterval(() => { void load(true); }, 5000);
    return () => clearInterval(t);
  }, [load]);

  const items = data?.items ?? [];
  const active = items.find((i) => i.is_active) || null;
  const choice = items.find((i) => i.id === selected) || null;
  const hedged = data?.open_hedged_positions ?? 0;
  const canActivate = !!choice && !choice.is_active && hedged === 0 && !busy;

  const activate = async () => {
    if (!choice) return;
    setConfirmOpen(false);
    setBusy(true);
    try {
      await adminApi.post(`/lp-connections/${choice.id}/activate`);
      toast.success(`${choice.name} is now the active LP — the connection switches within about 10 seconds`);
      await load(true);
    } catch (e: unknown) {
      toast.error(e instanceof Error ? e.message : 'Could not switch the LP');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4 max-w-3xl">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold text-text-primary flex items-center gap-2">
            <PlugZap size={18} className="text-accent" /> LP Connection
          </h1>
          <p className="text-xs text-text-tertiary mt-1">
            Choose which liquidity provider is active. The active LP supplies the prices and receives the A-book
            orders. Only one LP is active at a time; switching takes about 10 seconds.
          </p>
        </div>
        <button
          type="button"
          onClick={() => { void load(); }}
          className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-border-primary bg-bg-secondary text-xs font-medium text-text-primary transition-fast hover:bg-bg-hover"
        >
          <RefreshCw size={14} className="text-text-secondary" /> Refresh
        </button>
      </div>

      {loading ? (
        <div className="flex items-center justify-center py-16">
          <Loader2 size={20} className="animate-spin text-text-tertiary" />
        </div>
      ) : error ? (
        <div className="text-center py-16 text-xs text-danger">{error}</div>
      ) : (
        <>
          {/* Active LP and its live status */}
          <div className={`bg-bg-secondary border rounded-md p-4 flex flex-wrap items-center justify-between gap-4 ${active ? 'border-success/60' : 'border-border-primary'}`}>
            <div className="flex items-center gap-3">
              <Server size={18} className={active ? 'text-success' : 'text-text-tertiary'} />
              <div>
                <p className="text-xxs text-text-tertiary uppercase tracking-wide">Active LP</p>
                <p className="text-sm font-semibold text-text-primary">{active ? active.name : 'None'}</p>
                {active?.activated_at && (
                  <p className="text-xxs text-text-tertiary">since {formatDateTime(active.activated_at)}</p>
                )}
              </div>
            </div>
            {active && (
              <div className="flex flex-wrap items-center gap-4">
                <Dot on={active.live.pricing_logged_on} label="Pricing session" />
                <Dot on={active.live.trading_logged_on} label="Trading session" />
                <span className="text-xxs text-text-secondary tabular-nums">{active.live.symbols_live} symbols live</span>
                {!active.live.running && <span className="text-xxs text-warning">Switching to this LP…</span>}
              </div>
            )}
          </div>

          {/* Dropdown */}
          <div className="bg-bg-secondary border border-border-primary rounded-md p-4 space-y-3">
            <label htmlFor="lp-select" className="block text-xs font-semibold text-text-primary">Select LP</label>
            {items.length === 0 ? (
              <p className="text-xs text-text-tertiary">No LP has been added yet. LPs are added on the server by the technical team.</p>
            ) : (
              <>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    id="lp-select"
                    value={selected}
                    onChange={(e) => setSelected(e.target.value)}
                    className="text-xs py-2 pl-2 pr-7 min-w-[18rem] bg-bg-input border border-border-primary rounded-md text-text-primary"
                  >
                    {items.map((lp) => (
                      <option key={lp.id} value={lp.id}>
                        {lp.name}{lp.is_active ? '  (active)' : ''}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={!canActivate}
                    onClick={() => setConfirmOpen(true)}
                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-md bg-accent text-white text-xs font-medium hover:bg-accent-dark disabled:opacity-50"
                  >
                    {busy ? <Loader2 size={13} className="animate-spin" /> : <CheckCircle2 size={13} />} Activate
                  </button>
                </div>
                {choice && (
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xxs text-text-tertiary">
                    <span>Type: <span className="text-text-secondary">{choice.provider_label}</span></span>
                    <span>Pricing: <span className="text-text-secondary">{sessionLine(choice.pricing)}</span></span>
                    <span>Trading: <span className="text-text-secondary">{sessionLine(choice.trading)}</span></span>
                  </div>
                )}
                {choice?.is_active && <p className="text-xxs text-success">This LP is already active.</p>}
              </>
            )}
          </div>

          {hedged > 0 && (
            <div className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 p-3 text-xs text-text-primary">
              <AlertTriangle size={15} className="text-warning shrink-0 mt-0.5" />
              <span>
                {hedged} open position{hedged === 1 ? ' is' : 's are'} hedged at the active LP. The LP cannot be switched
                until {hedged === 1 ? 'it is' : 'they are'} closed — closes must go to the same LP.
              </span>
            </div>
          )}
          {data?.hub?.config_error && (
            <div className="flex items-start gap-2 rounded-md border border-danger/40 bg-danger/10 p-3 text-xs text-text-primary">
              <AlertTriangle size={15} className="text-danger shrink-0 mt-0.5" />
              <span>The LP setting cannot be read right now ({data.hub.config_error}); the current connection is kept.</span>
            </div>
          )}
        </>
      )}

      {confirmOpen && choice && (
        <div className="fixed inset-0 z-50 bg-bg-base/70 flex items-center justify-center p-4" onClick={() => setConfirmOpen(false)}>
          <div className="bg-bg-secondary border border-border-primary rounded-lg w-full max-w-md p-5 space-y-3" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-sm font-semibold text-text-primary">Activate {choice.name}?</h3>
            <p className="text-xs text-text-secondary">
              {active ? `${active.name} will be disconnected and ` : ''}{choice.name} becomes the active LP: its prices
              are used and A-book orders go to it. Prices pause for a few seconds while the connection switches.
            </p>
            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={() => setConfirmOpen(false)} className="px-3 py-1.5 rounded-md border border-border-primary text-xs text-text-secondary hover:bg-bg-hover">
                Cancel
              </button>
              <button
                type="button"
                onClick={() => { void activate(); }}
                className="px-3 py-1.5 rounded-md text-xs font-medium text-white bg-accent hover:bg-accent-dark"
              >
                Activate
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
