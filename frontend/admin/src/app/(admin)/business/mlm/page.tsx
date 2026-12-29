'use client';

import { useEffect, useState, useCallback } from 'react';
import { adminApi } from '@/lib/api';
import { cn } from '@/lib/utils';
import { Loader2, Save, AlertTriangle, Plus, Trash2 } from 'lucide-react';
import toast from 'react-hot-toast';

interface MLMLevel {
  level: number;
  distribution_pct: number;
}

type CommissionMode = 'percentage' | 'difference';

const MODES: { id: CommissionMode; title: string; body: string; example: string }[] = [
  {
    id: 'percentage',
    title: 'Percentage split',
    body: "The referring IB's per-lot rate is split up the chain by the level percentages below.",
    example: 'Rate $10, levels 50 / 20 / 30 → IB $5, IB above $2, next $3',
  },
  {
    id: 'difference',
    title: 'Rate difference (Master IB → Sub IB)',
    body: 'Every IB has its own per-lot rate (set in IB Program). The referring IB gets its rate; each IB above gets its own rate minus the rate below it. Master IBs can set their sub-IBs\' rates. Level percentages are not used.',
    example: 'Master $10 › Sub IB $7 › IB $5 → IB $5, Sub IB $2, Master $3',
  },
];

export default function MLMPage() {
  const [levels, setLevels] = useState<MLMLevel[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [mode, setMode] = useState<CommissionMode>('percentage');
  const [selfCommission, setSelfCommission] = useState(false);

  const fetchConfig = useCallback(async () => {
    setLoading(true);
    try {
      const res = await adminApi.get<{ mlm_levels: number; mlm_distribution: number[]; commission_mode?: CommissionMode; self_commission?: boolean }>('/business/mlm/config');
      setMode(res.commission_mode === 'difference' ? 'difference' : 'percentage');
      setSelfCommission(!!res.self_commission);
      const dist = res.mlm_distribution || [40, 25, 15, 10, 10];
      const count = res.mlm_levels || dist.length;
      const lvls: MLMLevel[] = [];
      for (let i = 0; i < count; i++) {
        lvls.push({ level: i + 1, distribution_pct: dist[i] ?? 0 });
      }
      setLevels(lvls);
    } catch (e: any) {
      toast.error(e.message || 'Failed to load MLM config');
      setLevels([40, 25, 15, 10, 10].map((p, i) => ({ level: i + 1, distribution_pct: p })));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { fetchConfig(); }, [fetchConfig]);

  const totalPct = levels.reduce((sum, l) => sum + l.distribution_pct, 0);
  const isOverLimit = totalPct > 100;

  const updateLevel = (idx: number, pct: number) => {
    setLevels((prev) => prev.map((l, i) => i === idx ? { ...l, distribution_pct: pct } : l));
  };

  const addLevel = () => {
    setLevels((prev) => {
      if (prev.length >= 20) return prev;
      return [...prev, { level: prev.length + 1, distribution_pct: 0 }];
    });
  };

  const removeLevel = (idx: number) => {
    setLevels((prev) => {
      if (prev.length <= 1) return prev;
      return prev.filter((_, i) => i !== idx).map((l, i) => ({ ...l, level: i + 1 }));
    });
  };

  const handleSave = async () => {
    if (isOverLimit) {
      toast.error('Total distribution exceeds 100%');
      return;
    }
    setSaving(true);
    try {
      await adminApi.put('/business/mlm/config', {
        mlm_levels: levels.length,
        mlm_distribution: levels.map(l => l.distribution_pct),
        commission_mode: mode,
        self_commission: selfCommission,
      });
      toast.success('MLM configuration saved');
    } catch (e: any) {
      toast.error(e.message || 'Failed to save');
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <div className="p-6 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-lg font-semibold text-text-primary">MLM Configuration</h1>
            <p className="text-xxs text-text-tertiary mt-0.5">Configure multi-level commission distribution percentages</p>
          </div>
          <button
            onClick={handleSave}
            disabled={saving || isOverLimit}
            className={cn(
              'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium transition-fast disabled:opacity-50',
              'bg-accent/15 text-accent border border-accent/30 hover:bg-accent/25',
            )}
          >
            <Save size={14} />
            {saving ? 'Saving...' : 'Save Configuration'}
          </button>
        </div>

        {!loading && (
          <div className="bg-bg-secondary border border-border-primary rounded-md">
            <div className="px-4 py-3 border-b border-border-primary">
              <h2 className="text-sm font-medium text-text-primary">Commission Mode</h2>
              <p className="text-xxs text-text-tertiary mt-0.5">How IB commission on each lot is shared up the IB chain. Applies to new trades after you save.</p>
            </div>
            <div className="p-4 grid grid-cols-1 md:grid-cols-2 gap-3">
              {MODES.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  onClick={() => setMode(m.id)}
                  className={cn(
                    'text-left rounded-md border p-3 transition-fast',
                    mode === m.id ? 'border-accent bg-accent/10' : 'border-border-primary hover:bg-bg-hover',
                  )}
                >
                  <div className="flex items-center gap-2">
                    <span className={cn('w-3 h-3 rounded-full border', mode === m.id ? 'border-accent bg-accent' : 'border-border-primary')} />
                    <span className="text-xs font-semibold text-text-primary">{m.title}</span>
                  </div>
                  <p className="text-xxs text-text-secondary mt-1.5">{m.body}</p>
                  <p className="text-xxs text-text-tertiary mt-1 font-mono">{m.example}</p>
                </button>
              ))}
            </div>
            <label className="mx-4 mb-4 flex cursor-pointer items-start gap-3 rounded-md border border-border-primary p-3 hover:bg-bg-hover">
              <input
                type="checkbox"
                checked={selfCommission}
                onChange={(e) => setSelfCommission(e.target.checked)}
                className="mt-0.5 h-4 w-4 accent-[var(--color-accent,#D60101)]"
              />
              <span>
                <span className="block text-xs font-semibold text-text-primary">Pay IBs commission on their own trades</span>
                <span className="block text-xxs text-text-secondary mt-1">
                  An IB&apos;s own live trade is paid as if the IB were its own client: the IB earns level 1 at its own rate and the IBs above it are paid as usual. Off: an IB&apos;s own trades pay only the IB who referred them.
                </span>
              </span>
            </label>
          </div>
        )}

        {loading ? (
          <div className="flex items-center justify-center py-12">
            <Loader2 size={20} className="animate-spin text-text-tertiary" />
          </div>
        ) : (
          <div className={cn('grid grid-cols-1 lg:grid-cols-2 gap-4', mode === 'difference' && 'opacity-50')}>
            <div className="bg-bg-secondary border border-border-primary rounded-md">
              <div className="px-4 py-3 border-b border-border-primary">
                <h2 className="text-sm font-medium text-text-primary">Level Distribution</h2>
              </div>
              <div className="p-4">
                <table className="w-full">
                  <thead>
                    <tr className="border-b border-border-primary">
                      <th className="text-left px-3 py-2 text-xxs font-medium text-text-tertiary uppercase tracking-wide">Level</th>
                      <th className="text-left px-3 py-2 text-xxs font-medium text-text-tertiary uppercase tracking-wide">Distribution %</th>
                      <th className="text-right px-3 py-2 text-xxs font-medium text-text-tertiary uppercase tracking-wide">Visual</th>
                      <th className="w-10" />
                    </tr>
                  </thead>
                  <tbody>
                    {levels.map((lvl, idx) => (
                      <tr key={lvl.level} className="border-b border-border-primary/50">
                        <td className="px-3 py-3">
                          <span className="inline-flex items-center justify-center w-6 h-6 rounded-full text-xxs font-semibold bg-accent/15 text-accent">
                            {lvl.level}
                          </span>
                        </td>
                        <td className="px-3 py-3">
                          <input
                            type="number"
                            min={0}
                            max={100}
                            step={0.1}
                            value={lvl.distribution_pct}
                            onChange={(e) => updateLevel(idx, parseFloat(e.target.value) || 0)}
                            className="w-24 text-xs py-1.5 px-2 bg-bg-input border border-border-primary rounded-md font-mono tabular-nums text-right"
                          />
                          <span className="ml-1.5 text-xxs text-text-tertiary">%</span>
                        </td>
                        <td className="px-3 py-3">
                          <div className="flex items-center justify-end gap-2">
                            <div className="w-32 h-2 bg-bg-tertiary rounded-full overflow-hidden">
                              <div
                                className="h-full bg-accent rounded-full transition-all duration-300"
                                style={{ width: `${Math.min(lvl.distribution_pct, 100)}%` }}
                              />
                            </div>
                            <span className="text-xxs text-text-tertiary font-mono tabular-nums w-10 text-right">
                              {lvl.distribution_pct.toFixed(1)}%
                            </span>
                          </div>
                        </td>
                        <td className="px-2 py-3 text-right">
                          <button
                            onClick={() => removeLevel(idx)}
                            disabled={levels.length <= 1}
                            title="Remove level"
                            className="p-1 rounded text-danger hover:bg-danger/10 disabled:opacity-30 disabled:cursor-not-allowed"
                          >
                            <Trash2 size={12} />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>

                <button
                  onClick={addLevel}
                  disabled={levels.length >= 20}
                  className="mt-3 w-full inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-md text-xxs font-medium bg-accent/10 text-accent border border-accent/25 hover:bg-accent/20 transition-fast disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  <Plus size={12} /> Add Level
                </button>

                <div className={cn('mt-4 p-3 rounded-md border flex items-center gap-2', isOverLimit ? 'bg-danger/10 border-danger/30' : 'bg-bg-tertiary border-border-primary')}>
                  {isOverLimit && <AlertTriangle size={14} className="text-danger shrink-0" />}
                  <div>
                    <p className={cn('text-xs font-medium', isOverLimit ? 'text-danger' : 'text-text-primary')}>
                      Total: <span className="font-mono tabular-nums">{totalPct.toFixed(1)}%</span>
                    </p>
                    {isOverLimit && (
                      <p className="text-xxs text-danger/80 mt-0.5">Total distribution must not exceed 100%</p>
                    )}
                  </div>
                </div>
              </div>
            </div>

            <div className="bg-bg-secondary border border-border-primary rounded-md">
              <div className="px-4 py-3 border-b border-border-primary">
                <h2 className="text-sm font-medium text-text-primary">Level Breakdown</h2>
                <p className="text-xxs text-text-tertiary mt-0.5">Visual representation of commission flow</p>
              </div>
              <div className="p-4 space-y-3">
                {levels.map((lvl) => (
                  <div key={lvl.level} className="flex items-center gap-3">
                    <div className="w-20 shrink-0">
                      <p className="text-xxs text-text-tertiary">Level {lvl.level}</p>
                    </div>
                    <div className="flex-1 h-8 bg-bg-tertiary rounded-md overflow-hidden relative">
                      <div
                        className={cn(
                          'h-full rounded-md transition-all duration-300',
                          lvl.level === 1 ? 'bg-accent' : lvl.level === 2 ? 'bg-accent/80' : lvl.level === 3 ? 'bg-accent/60' : lvl.level === 4 ? 'bg-accent/40' : 'bg-accent/20',
                        )}
                        style={{ width: `${Math.min(lvl.distribution_pct, 100)}%` }}
                      />
                      {lvl.distribution_pct > 0 && (
                        <span className="absolute inset-0 flex items-center justify-center text-xxs font-medium text-text-primary">
                          {lvl.distribution_pct.toFixed(1)}%
                        </span>
                      )}
                    </div>
                  </div>
                ))}
                <div className="pt-3 border-t border-border-primary">
                  <div className="flex items-center justify-between">
                    <span className="text-xxs text-text-tertiary">Remaining (Broker)</span>
                    <span className={cn('text-xs font-mono tabular-nums font-medium', isOverLimit ? 'text-danger' : 'text-success')}>
                      {(100 - totalPct).toFixed(1)}%
                    </span>
                  </div>
                </div>
              </div>
            </div>
          </div>
        )}
      </div>
    </>
  );
}
