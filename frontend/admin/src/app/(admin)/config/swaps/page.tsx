'use client';

import { useCallback, useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { adminApi } from '@/lib/api';
import toast from 'react-hot-toast';
import { Loader2, Plus, Save, Search, Trash2, X } from 'lucide-react';

interface Instrument { id: string; symbol: string; display_name: string; segment: string; segment_id: string | null; is_active?: boolean; }
interface AccountGroup { id: string; name: string; }
interface SwapRow {
  _key: string;
  scope: string;
  instrument_id: string | null;
  segment_id: string | null;
  user_id: string | null;
  account_group_id: string | null;
  swap_long: number;
  swap_short: number;
  triple_swap_day: number;
  swap_free: boolean;
  is_enabled: boolean;
  _user_label?: string;
}

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const newKey = () => `row_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;

export default function SwapsPage() {
  const [instruments, setInstruments] = useState<Instrument[]>([]);
  const [accountGroups, setAccountGroups] = useState<AccountGroup[]>([]);
  const [rows, setRows] = useState<SwapRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [userSearchKey, setUserSearchKey] = useState<string | null>(null);
  const [userSearchQuery, setUserSearchQuery] = useState('');
  const [userSearchResults, setUserSearchResults] = useState<{ id: string; name: string; email: string }[]>([]);
  // Per-symbol table (MT4-style): one line per active symbol.
  const [symQuery, setSymQuery] = useState('');
  const [symSegment, setSymSegment] = useState('');
  const [bulk, setBulk] = useState({ long: '', short: '', triple: '2' });

  const fetchData = useCallback(async () => {
    setLoading(true);
    try {
      const [instRes, swapRes, agRes] = await Promise.all([
        adminApi.get<{ items: Instrument[] }>('/config/instruments'),
        adminApi.get<any[]>('/config/swaps'),
        adminApi.get<{ items?: AccountGroup[] } | AccountGroup[]>('/account-types'),
      ]);
      setInstruments(instRes.items || []);
      const ags = Array.isArray(agRes) ? agRes : (agRes?.items || []);
      setAccountGroups(ags);
      setRows((swapRes || []).map((c: any) => ({
        _key: newKey(),
        scope: c.scope, instrument_id: c.instrument_id, segment_id: c.segment_id, user_id: c.user_id,
        account_group_id: c.account_group_id || null,
        swap_long: c.swap_long, swap_short: c.swap_short, triple_swap_day: c.triple_swap_day ?? 2,
        swap_free: c.swap_free ?? false, is_enabled: c.is_enabled,
        _user_label: c.user_id ? `User ${c.user_id.slice(0, 8)}` : undefined,
      })));
    } catch (e: any) { toast.error(e.message || 'Failed to load'); } finally { setLoading(false); }
  }, []);

  useEffect(() => { fetchData(); }, [fetchData]);

  const addRow = (scope: string) => setRows(prev => [...prev, {
    _key: newKey(), scope, instrument_id: null, segment_id: null, user_id: null,
    account_group_id: null,
    swap_long: -5, swap_short: -3, triple_swap_day: 2, swap_free: false, is_enabled: true,
  }]);
  const updateRow = (key: string, field: string, val: any) => {
    setRows(prev => prev.map(r => {
      if (r._key !== key) return r;
      const u: SwapRow = { ...r, [field]: val };
      if (field === 'instrument_id') { const inst = instruments.find(x => x.id === val); u.segment_id = inst?.segment_id || null; }
      return u;
    }));
  };
  const removeRow = async (key: string) => {
    const next = rows.filter(r => r._key !== key);
    setRows(next);
    try {
      const cleaned = next.filter(r =>
        !(r.scope === 'user' && !r.user_id) &&
        !(r.scope === 'instrument' && !r.instrument_id) &&
        !(r.scope === 'account_group' && !r.account_group_id),
      );
      await adminApi.put('/config/swaps', {
        configs: cleaned.map(r => ({
          scope: r.scope, instrument_id: r.instrument_id, segment_id: r.segment_id,
          user_id: r.user_id, account_group_id: r.account_group_id,
          swap_long: r.swap_long, swap_short: r.swap_short,
          triple_swap_day: r.triple_swap_day, swap_free: r.swap_free, is_enabled: r.is_enabled,
        })),
      });
      toast.success('Rule removed');
    } catch (e: any) {
      toast.error(e.message || 'Could not delete — restoring');
      fetchData();
    }
  };

  const symbolRuleFor = (instId: string) => rows.find(r => r.scope === 'instrument' && r.instrument_id === instId);
  const setSymbolField = (inst: Instrument, field: 'swap_long' | 'swap_short' | 'triple_swap_day' | 'swap_free' | 'is_enabled', val: number | boolean) => {
    setRows(prev => {
      const i = prev.findIndex(r => r.scope === 'instrument' && r.instrument_id === inst.id);
      if (i >= 0) {
        const next = prev.slice(); next[i] = { ...next[i], [field]: val }; return next;
      }
      return [...prev, {
        _key: newKey(), scope: 'instrument', instrument_id: inst.id, segment_id: inst.segment_id, user_id: null,
        account_group_id: null, swap_long: 0, swap_short: 0, triple_swap_day: 2, swap_free: false, is_enabled: true,
        [field]: val,
      } as SwapRow];
    });
  };
  const clearSymbol = (instId: string) => setRows(prev => prev.filter(r => !(r.scope === 'instrument' && r.instrument_id === instId)));
  const applyBulk = (list: Instrument[]) => {
    const lng = bulk.long === '' ? null : parseFloat(bulk.long);
    const sht = bulk.short === '' ? null : parseFloat(bulk.short);
    if ((lng !== null && isNaN(lng)) || (sht !== null && isNaN(sht))) { toast.error('Long / Short must be numbers'); return; }
    if (lng === null && sht === null) { toast.error('Enter Long and/or Short first'); return; }
    const tri = parseInt(bulk.triple, 10);
    setRows(prev => {
      const next = prev.slice();
      for (const inst of list) {
        const i = next.findIndex(r => r.scope === 'instrument' && r.instrument_id === inst.id);
        const base: SwapRow = i >= 0 ? next[i] : {
          _key: newKey(), scope: 'instrument', instrument_id: inst.id, segment_id: inst.segment_id, user_id: null,
          account_group_id: null, swap_long: 0, swap_short: 0, triple_swap_day: 2, swap_free: false, is_enabled: true,
        };
        const upd = { ...base, swap_long: lng ?? base.swap_long, swap_short: sht ?? base.swap_short, triple_swap_day: tri };
        if (i >= 0) next[i] = upd; else next.push(upd);
      }
      return next;
    });
    toast.success(`Set on ${list.length} symbol${list.length === 1 ? '' : 's'} — press Save All`);
  };

  const searchUsers = async (q: string, key: string) => {
    setUserSearchQuery(q); setUserSearchKey(key);
    if (q.length < 2) { setUserSearchResults([]); return; }
    try { const d = await adminApi.get<{ users: any[] }>('/users', { search: q, per_page: '8' }); setUserSearchResults((d.users || []).map((u: any) => ({ id: u.id, name: u.name, email: u.email }))); } catch {}
  };
  const selectUser = (key: string, u: { id: string; name: string; email: string }) => {
    setRows(prev => prev.map(r => r._key === key ? { ...r, user_id: u.id, _user_label: `${u.name} (${u.email})` } : r));
    setUserSearchKey(null); setUserSearchQuery(''); setUserSearchResults([]);
  };

  const saveAll = async () => {
    const badUser = rows.find(r => r.scope === 'user' && !r.user_id);
    if (badUser) { toast.error('Pick a user for every Per-User rule or remove that row.'); return; }
    const badGroup = rows.find(r => r.scope === 'account_group' && !r.account_group_id);
    if (badGroup) { toast.error('Pick an account group for every Per-Account-Group rule or remove that row.'); return; }
    const cleaned = rows.filter(r => !(r.scope === 'instrument' && !r.instrument_id));
    setSaving(true);
    try {
      await adminApi.put('/config/swaps', { configs: cleaned.map(r => ({
        scope: r.scope, instrument_id: r.instrument_id, segment_id: r.segment_id,
        user_id: r.user_id, account_group_id: r.account_group_id,
        swap_long: r.swap_long, swap_short: r.swap_short,
        triple_swap_day: r.triple_swap_day, swap_free: r.swap_free, is_enabled: r.is_enabled,
      })) });
      toast.success('Swaps saved'); fetchData();
    } catch (e: any) { toast.error(e.message || 'Save failed'); } finally { setSaving(false); }
  };

  if (loading) return <><div className="flex items-center justify-center h-96"><Loader2 size={20} className="animate-spin text-text-tertiary" /></div></>;

  const globalRows = rows.filter(r => r.scope === 'default');
  // Old "instrument" rows with no symbol (= all) are kept as-is on save.
  const segments = Array.from(new Set(instruments.filter(i => i.is_active !== false).map(i => i.segment).filter(Boolean))).sort();
  const shownSymbols = instruments
    .filter(i => i.is_active !== false)
    .filter(i => !symSegment || i.segment === symSegment)
    .filter(i => { const q = symQuery.trim().toLowerCase(); return !q || i.symbol.toLowerCase().includes(q) || (i.display_name || '').toLowerCase().includes(q); })
    .sort((a, b) => (a.segment || '').localeCompare(b.segment || '') || a.symbol.localeCompare(b.symbol));
  const withRule = instruments.filter(i => symbolRuleFor(i.id)).length;

  const renderSymbolTable = () => (
    <div className="bg-bg-secondary border border-border-primary rounded-md">
      <div className="px-4 py-2.5 border-b border-border-primary flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-xs font-semibold text-text-primary">Per Symbol <span className="font-normal text-text-tertiary">({withRule} with own rate · {shownSymbols.length} shown)</span></h3>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search size={12} className="absolute left-2 top-1/2 -translate-y-1/2 text-text-tertiary" />
            <input value={symQuery} onChange={e => setSymQuery(e.target.value)} placeholder="Search symbol"
              className="w-36 pl-6 pr-2 py-1 text-xs bg-bg-input border border-border-primary rounded text-text-primary placeholder:text-text-tertiary" />
          </div>
          <select value={symSegment} onChange={e => setSymSegment(e.target.value)} className="text-xs py-1 pl-2 pr-6 appearance-none bg-bg-input border border-border-primary rounded text-text-primary">
            <option value="">All categories</option>
            {segments.map(sg => <option key={sg} value={sg}>{sg}</option>)}
          </select>
        </div>
      </div>
      <div className="px-4 py-2 border-b border-border-primary bg-bg-tertiary/30 flex flex-wrap items-center gap-2 text-xxs text-text-tertiary">
        <span>Set for all shown:</span>
        <input type="number" step="0.01" placeholder="Long" value={bulk.long} onChange={e => setBulk({ ...bulk, long: e.target.value })} className="w-20 px-1.5 py-1 text-xs bg-bg-input border border-border-primary rounded font-mono tabular-nums text-text-primary" />
        <input type="number" step="0.01" placeholder="Short" value={bulk.short} onChange={e => setBulk({ ...bulk, short: e.target.value })} className="w-20 px-1.5 py-1 text-xs bg-bg-input border border-border-primary rounded font-mono tabular-nums text-text-primary" />
        <select value={bulk.triple} onChange={e => setBulk({ ...bulk, triple: e.target.value })} className="text-xs py-1 pl-1.5 pr-5 appearance-none bg-bg-input border border-border-primary rounded text-text-primary">
          {DAYS.slice(0, 5).map((d, i) => <option key={i} value={i}>Triple {d}</option>)}
        </select>
        <button type="button" onClick={() => applyBulk(shownSymbols)} className="px-2 py-1 rounded border border-border-primary text-text-secondary hover:bg-bg-hover">Apply to {shownSymbols.length}</button>
      </div>
      <div className="max-h-[560px] overflow-y-auto">
        <table className="w-full">
          <thead className="sticky top-0 bg-bg-secondary z-10"><tr className="border-b border-border-primary bg-bg-tertiary/40">
            {['Symbol', 'Category', 'Long (USD/lot)', 'Short (USD/lot)', 'Triple', 'Free', 'On', ''].map(c => (
              <th key={c} className="text-left px-3 py-2 text-xxs font-medium text-text-tertiary uppercase tracking-wide">{c}</th>
            ))}
          </tr></thead>
          <tbody>
            {shownSymbols.length === 0 ? (
              <tr><td colSpan={8} className="px-4 py-6 text-center text-xxs text-text-tertiary">No symbols match.</td></tr>
            ) : shownSymbols.map(inst => {
              const r = symbolRuleFor(inst.id);
              return (
                <tr key={inst.id} className={cn('border-b border-border-primary/50 hover:bg-bg-hover/30', !r && 'opacity-70')}>
                  <td className="px-3 py-1.5 text-xs font-semibold text-text-primary">{inst.symbol}</td>
                  <td className="px-3 py-1.5 text-xxs text-text-tertiary">{inst.segment || '—'}</td>
                  <td className="px-3 py-1.5"><input type="number" step="0.01" value={r ? r.swap_long : ''} placeholder="—" onChange={e => setSymbolField(inst, 'swap_long', parseFloat(e.target.value) || 0)} className="w-20 px-1.5 py-1 text-xs bg-bg-input border border-border-primary rounded font-mono tabular-nums text-text-primary placeholder:text-text-tertiary" /></td>
                  <td className="px-3 py-1.5"><input type="number" step="0.01" value={r ? r.swap_short : ''} placeholder="—" onChange={e => setSymbolField(inst, 'swap_short', parseFloat(e.target.value) || 0)} className="w-20 px-1.5 py-1 text-xs bg-bg-input border border-border-primary rounded font-mono tabular-nums text-text-primary placeholder:text-text-tertiary" /></td>
                  <td className="px-3 py-1.5"><select value={r ? r.triple_swap_day : 2} onChange={e => setSymbolField(inst, 'triple_swap_day', parseInt(e.target.value))} className="text-xs py-1 pl-1.5 pr-5 appearance-none bg-bg-input border border-border-primary rounded text-text-primary w-16">{DAYS.map((d, i) => <option key={i} value={i}>{d}</option>)}</select></td>
                  <td className="px-3 py-1.5"><button onClick={() => setSymbolField(inst, 'swap_free', !(r?.swap_free))} className={cn('w-8 h-4 rounded-full transition-fast relative', r?.swap_free ? 'bg-success' : 'bg-bg-hover border border-border-primary')}><span className={cn('absolute top-0.5 w-3 h-3 rounded-full bg-white shadow transition-fast', r?.swap_free ? 'left-[16px]' : 'left-0.5')} /></button></td>
                  <td className="px-3 py-1.5">{r ? <button onClick={() => setSymbolField(inst, 'is_enabled', !r.is_enabled)} className={cn('w-8 h-4 rounded-full transition-fast relative', r.is_enabled ? 'bg-accent' : 'bg-bg-hover border border-border-primary')}><span className={cn('absolute top-0.5 w-3 h-3 rounded-full bg-white shadow transition-fast', r.is_enabled ? 'left-[16px]' : 'left-0.5')} /></button> : <span className="text-xxs text-text-tertiary">default</span>}</td>
                  <td className="px-3 py-1.5">{r && <button type="button" onClick={() => clearSymbol(inst.id)} className="p-1 text-text-tertiary hover:text-danger transition-fast" title="Remove this symbol's own rate (falls back to Default)"><Trash2 size={12} /></button>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="px-4 py-2 text-xxs text-text-tertiary border-t border-border-primary">
        Grey rows have no own rate and use the Default rule (or no swap). Changes here are kept until you press <b>Save All</b>.
      </p>
    </div>
  );
  const groupRows = rows.filter(r => r.scope === 'account_group');
  const userRows = rows.filter(r => r.scope === 'user');

  const renderTable = (title: string, items: SwapRow[], scopeType: string) => {
    const leadingCols =
      scopeType === 'instrument' ? ['Instrument']
      : scopeType === 'account_group' ? ['Account Group', 'Instrument']
      : scopeType === 'user' ? ['User', 'Instrument']
      : [];
    const headers = leadingCols.concat(['Long (USD/lot)', 'Short (USD/lot)', 'Triple', 'Free', 'On', '']);
    return (
      <div className="bg-bg-secondary border border-border-primary rounded-md">
        <div className="px-4 py-2.5 border-b border-border-primary flex items-center justify-between">
          <h3 className="text-xs font-semibold text-text-primary">{title}</h3>
          <button onClick={() => addRow(scopeType)} className="inline-flex items-center gap-1 px-2 py-1 text-xxs font-medium text-text-secondary border border-border-primary rounded hover:bg-bg-hover transition-fast"><Plus size={11} /> Add</button>
        </div>
        <div className="overflow-visible">
          <table className="w-full">
            <thead><tr className="border-b border-border-primary bg-bg-tertiary/40">
              {headers.map(c => (
                <th key={c} className="text-left px-3 py-2 text-xxs font-medium text-text-tertiary uppercase tracking-wide">{c}</th>
              ))}
            </tr></thead>
            <tbody>
              {items.length === 0 ? <tr><td colSpan={headers.length} className="px-4 py-6 text-center text-xxs text-text-tertiary">No rules.</td></tr> : items.map(r => {
                const k = r._key;
                return (
                  <tr key={k} className="border-b border-border-primary/50 hover:bg-bg-hover/30">
                    {scopeType === 'account_group' && (
                      <td className="px-3 py-2">
                        <select
                          value={r.account_group_id || ''}
                          onChange={e => updateRow(k, 'account_group_id', e.target.value || null)}
                          className="text-xs py-1 pl-2 pr-6 appearance-none bg-bg-input border border-border-primary rounded text-text-primary w-36"
                        >
                          <option value="">— Choose group —</option>
                          {accountGroups.map(g => <option key={g.id} value={g.id}>{g.name}</option>)}
                        </select>
                      </td>
                    )}
                    {scopeType === 'user' && (
                      <td className="px-3 py-2">
                        {r._user_label ? (
                          <div className="flex items-center gap-1"><span className="text-xs text-text-primary truncate max-w-[140px]">{r._user_label}</span><button onClick={() => setRows(prev => prev.map(x => x._key === k ? { ...x, user_id: null, _user_label: undefined } : x))} className="text-text-tertiary hover:text-danger"><X size={10} /></button></div>
                        ) : (
                          <div className="relative">
                            <input type="text" value={userSearchKey === k ? userSearchQuery : ''} onChange={e => searchUsers(e.target.value, k)} onFocus={() => setUserSearchKey(k)} placeholder="Search user..." className="w-36 px-2 py-1 text-xxs bg-bg-input border border-border-primary rounded text-text-primary placeholder:text-text-tertiary" />
                            {userSearchKey === k && userSearchResults.length > 0 && (
                              <div className="absolute left-0 right-0 top-full mt-1 z-20 max-h-32 overflow-y-auto border border-border-primary rounded bg-bg-secondary shadow-dropdown">
                                {userSearchResults.map(u => <button key={u.id} onClick={() => selectUser(k, u)} className="w-full text-left px-2 py-1.5 text-xxs hover:bg-bg-hover border-b border-border-primary/50 last:border-0"><span className="text-text-primary">{u.name}</span> <span className="text-text-tertiary">{u.email}</span></button>)}
                              </div>
                            )}
                          </div>
                        )}
                      </td>
                    )}
                    {(scopeType === 'instrument' || scopeType === 'user' || scopeType === 'account_group') && (
                      <td className="px-3 py-2"><select value={r.instrument_id || ''} onChange={e => updateRow(k, 'instrument_id', e.target.value || null)} className="text-xs py-1 pl-2 pr-6 appearance-none bg-bg-input border border-border-primary rounded text-text-primary w-28"><option value="">All</option>{instruments.map(i => <option key={i.id} value={i.id}>{i.symbol}</option>)}</select></td>
                    )}
                    <td className="px-3 py-2"><input type="number" step="0.01" value={r.swap_long} onChange={e => updateRow(k, 'swap_long', parseFloat(e.target.value) || 0)} className="w-16 px-1.5 py-1 text-xs bg-bg-input border border-border-primary rounded font-mono tabular-nums text-text-primary" /></td>
                    <td className="px-3 py-2"><input type="number" step="0.01" value={r.swap_short} onChange={e => updateRow(k, 'swap_short', parseFloat(e.target.value) || 0)} className="w-16 px-1.5 py-1 text-xs bg-bg-input border border-border-primary rounded font-mono tabular-nums text-text-primary" /></td>
                    <td className="px-3 py-2"><select value={r.triple_swap_day} onChange={e => updateRow(k, 'triple_swap_day', parseInt(e.target.value))} className="text-xs py-1 pl-1.5 pr-5 appearance-none bg-bg-input border border-border-primary rounded text-text-primary w-16">{DAYS.map((d, i) => <option key={i} value={i}>{d}</option>)}</select></td>
                    <td className="px-3 py-2"><button onClick={() => updateRow(k, 'swap_free', !r.swap_free)} className={cn('w-8 h-4 rounded-full transition-fast relative', r.swap_free ? 'bg-success' : 'bg-bg-hover border border-border-primary')}><span className={cn('absolute top-0.5 w-3 h-3 rounded-full bg-white shadow transition-fast', r.swap_free ? 'left-[16px]' : 'left-0.5')} /></button></td>
                    <td className="px-3 py-2"><button onClick={() => updateRow(k, 'is_enabled', !r.is_enabled)} className={cn('w-8 h-4 rounded-full transition-fast relative', r.is_enabled ? 'bg-accent' : 'bg-bg-hover border border-border-primary')}><span className={cn('absolute top-0.5 w-3 h-3 rounded-full bg-white shadow transition-fast', r.is_enabled ? 'left-[16px]' : 'left-0.5')} /></button></td>
                    <td className="px-3 py-2"><button type="button" onClick={(e) => { e.preventDefault(); e.stopPropagation(); void removeRow(k); }} className="p-1 text-text-tertiary hover:text-danger transition-fast" title="Delete rule"><Trash2 size={12} /></button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    );
  };

  return (
    <>
      <div className="p-6 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-lg font-semibold text-text-primary">Swap Configuration</h1>
            <p className="text-xxs text-text-tertiary mt-0.5">
              Long / Short are USD per lot per night, as in MT4: negative = the client pays,
              positive = the client is paid. Booked at the daily rollover (00:00 server time,
              17:00 New York) on every position open at that moment, Monday to Friday nights;
              the Triple day books 3 nights to cover the weekend. Priority: User &gt; Account
              Group &gt; Instrument &gt; Default. No rule = no swap. Swap-free (Islamic) users
              and account types are never charged.
            </p>
          </div>
          <button onClick={saveAll} disabled={saving} className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-white bg-accent rounded-md hover:bg-accent-light disabled:opacity-50 transition-fast">
            {saving ? <Loader2 size={13} className="animate-spin" /> : <Save size={13} />} Save All
          </button>
        </div>
        {renderTable('Default (All Instruments)', globalRows, 'default')}
        {renderSymbolTable()}
        {renderTable('Per Account Group (Tier override)', groupRows, 'account_group')}
        {renderTable('Per User (Override)', userRows, 'user')}
      </div>
    </>
  );
}
