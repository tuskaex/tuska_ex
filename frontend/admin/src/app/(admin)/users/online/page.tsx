'use client';

import { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import toast from 'react-hot-toast';
import { ArrowLeft, Loader2, Monitor, RefreshCw, Smartphone, Globe } from 'lucide-react';
import { adminApi } from '@/lib/api';

interface OnlineUser {
  user_id: string;
  name: string;
  email: string;
  country: string | null;
  ip: string | null;
  device: string;
  source: 'web' | 'desktop' | string;
  account_number: string | null;
  last_seen: string | null;
}

function ago(iso: string | null): string {
  if (!iso) return '—';
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  if (s < 60) return `${s}s ago`;
  return `${Math.floor(s / 60)}m ${s % 60}s ago`;
}

export default function OnlineUsersPage() {
  const [rows, setRows] = useState<OnlineUser[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [, tick] = useState(0);

  const load = useCallback(async () => {
    setBusy(true);
    try {
      const r = await adminApi.get<{ total: number; items: OnlineUser[] }>('/users/online');
      setRows(r.items || []);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : 'Failed to load online users');
      setRows((prev) => prev ?? []);
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    load();
    const refresh = setInterval(load, 15000);
    const clock = setInterval(() => tick((n) => n + 1), 1000);
    return () => { clearInterval(refresh); clearInterval(clock); };
  }, [load]);

  return (
    <div className="p-3 sm:p-6 space-y-4 sm:space-y-5 min-w-0 max-w-full">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-3">
          <Link href="/users" className="p-2 rounded-lg border border-border-primary hover:bg-bg-hover text-text-secondary">
            <ArrowLeft size={16} />
          </Link>
          <div>
            <h1 className="text-xl font-bold text-text-primary flex items-center gap-2">
              <span className="w-2.5 h-2.5 rounded-full bg-success animate-pulse" />
              Online users {rows ? `(${rows.length})` : ''}
            </h1>
            <p className="text-sm text-text-tertiary mt-1">
              Clients active in the last 5 minutes on the web portal or the desktop terminal. Refreshes every 15 seconds.
            </p>
          </div>
        </div>
        <button type="button" onClick={load} disabled={busy}
          className="inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg border border-border-primary bg-bg-secondary text-sm text-text-primary font-medium transition-fast hover:bg-bg-hover disabled:opacity-50">
          <RefreshCw size={16} className={busy ? 'animate-spin' : ''} /> Refresh
        </button>
      </div>

      <div className="bg-bg-secondary border border-border-primary rounded-lg overflow-x-auto">
        {rows === null ? (
          <div className="py-16 flex justify-center"><Loader2 className="animate-spin text-text-tertiary" size={22} /></div>
        ) : rows.length === 0 ? (
          <p className="py-16 text-center text-sm text-text-tertiary">Nobody is online right now</p>
        ) : (
          <table className="w-full text-sm">
            <thead className="bg-bg-tertiary text-text-tertiary text-left text-xs">
              <tr>
                <th className="px-4 py-3 font-medium">Client</th>
                <th className="px-4 py-3 font-medium">IP address</th>
                <th className="px-4 py-3 font-medium">Where</th>
                <th className="px-4 py-3 font-medium">Device</th>
                <th className="px-4 py-3 font-medium">Country</th>
                <th className="px-4 py-3 font-medium">Last active</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.user_id} className="border-t border-border-primary hover:bg-bg-hover/40">
                  <td className="px-4 py-3">
                    <Link href={`/users/${r.user_id}`} className="font-medium text-text-primary hover:text-accent">{r.name}</Link>
                    <div className="text-xs text-text-tertiary">{r.email}</div>
                  </td>
                  <td className="px-4 py-3 font-mono text-xs select-all">{r.ip || '—'}</td>
                  <td className="px-4 py-3">
                    {r.source === 'desktop' ? (
                      <span className="inline-flex items-center gap-1.5 text-xs"><Monitor size={14} className="text-text-tertiary" />Desktop terminal{r.account_number ? <span className="font-mono text-text-tertiary">· {r.account_number}</span> : null}</span>
                    ) : (
                      <span className="inline-flex items-center gap-1.5 text-xs"><Globe size={14} className="text-text-tertiary" />Web</span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-xs text-text-secondary">
                    <span className="inline-flex items-center gap-1.5">
                      {/android|iphone|ipad|mobile/i.test(r.device) ? <Smartphone size={14} className="text-text-tertiary" /> : null}
                      {r.device || '—'}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-xs text-text-secondary">{r.country || '—'}</td>
                  <td className="px-4 py-3 text-xs text-text-tertiary tabular-nums">{ago(r.last_seen)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
