'use client';

/**
 * Admin dialogs for client accounts: create a client, open another trading
 * account, set a new password (login / master / investor) and move an account
 * to another account type.
 *
 * Passwords are never readable afterwards — they are stored only as a hash.
 * A password the admin sets or generates is shown here ONCE, with Copy, so it
 * can be handed to the client. Closing the dialog forgets it.
 */

import { useEffect, useState } from 'react';
import { adminApi } from '@/lib/api';
import toast from 'react-hot-toast';
import { Check, Copy, KeyRound, Loader2, X } from 'lucide-react';

export interface AccountTypeOption {
  id: string;
  name: string;
  is_demo: boolean;
  leverage_default: number;
  max_leverage: number;
}

export interface ClientAccountLite {
  id: string;
  account_number: string;
  is_demo?: boolean;
  account_type?: string | null;
  account_group_id?: string | null;
  leverage?: number | null;
}

const inputCls =
  'w-full text-sm py-2 px-3 bg-bg-input border border-border-primary rounded-md text-text-primary focus:outline-none focus:border-accent';
const labelCls = 'block text-xxs text-text-tertiary mb-1';
const btnPrimary =
  'px-4 py-2 rounded-md bg-accent text-white text-sm font-semibold hover:bg-accent-dark disabled:opacity-50 inline-flex items-center gap-2';
const btnGhost =
  'px-4 py-2 rounded-md border border-border-primary text-sm text-text-secondary hover:bg-bg-hover';

function errText(e: unknown): string {
  return e instanceof Error ? e.message : 'Request failed';
}

export function ModalShell({ open, onClose, title, children, wide }: {
  open: boolean; onClose: () => void; title: string; children: React.ReactNode; wide?: boolean;
}) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center animate-fade-in">
      <div className="absolute inset-0 bg-bg-base/75 backdrop-blur-sm" onClick={onClose} />
      <div className={`relative bg-bg-secondary border border-border-primary rounded-t-xl sm:rounded-xl shadow-modal w-full ${wide ? 'sm:max-w-2xl' : 'sm:max-w-lg'} sm:mx-4 p-6 animate-slide-down max-h-[90vh] overflow-y-auto`}>
        <div className="flex items-center justify-between mb-5">
          <h3 className="text-base font-bold text-text-primary">{title}</h3>
          <button onClick={onClose} className="p-2 rounded-lg hover:bg-bg-hover transition-fast text-text-tertiary hover:text-text-primary">
            <X size={16} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

function CopyRow({ label, value }: { label: string; value: string }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setDone(true);
      setTimeout(() => setDone(false), 1500);
    } catch {
      toast.error('Copy failed — select the text and copy it');
    }
  };
  return (
    <div className="flex items-center justify-between gap-3 py-2 border-b border-border-primary/40 last:border-0">
      <span className="text-xs text-text-tertiary">{label}</span>
      <div className="flex items-center gap-2 min-w-0">
        <code className="font-mono text-sm text-text-primary select-all break-all">{value}</code>
        <button onClick={copy} className="p-1.5 rounded hover:bg-bg-hover text-text-tertiary hover:text-text-primary" title="Copy">
          {done ? <Check size={14} className="text-success" /> : <Copy size={14} />}
        </button>
      </div>
    </div>
  );
}

/** One-time display of credentials, with Copy all. */
export function SecretsPanel({ rows, onDone }: { rows: { label: string; value: string }[]; onDone: () => void }) {
  const copyAll = async () => {
    try {
      await navigator.clipboard.writeText(rows.map((r) => `${r.label}: ${r.value}`).join('\n'));
      toast.success('Copied');
    } catch {
      toast.error('Copy failed');
    }
  };
  return (
    <div className="space-y-4">
      <div className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs text-text-secondary flex gap-2">
        <KeyRound size={14} className="shrink-0 mt-0.5 text-warning" />
        <span>
          Shown <b>only once</b>. Copy these now and send them to the client. Passwords are stored encrypted (hashed),
          so nobody can view them later — you can only set a new one.
        </span>
      </div>
      <div className="rounded-md border border-border-primary bg-bg-primary px-3">
        {rows.map((r) => <CopyRow key={r.label} label={r.label} value={r.value} />)}
      </div>
      <div className="flex justify-end gap-2">
        <button onClick={copyAll} className={btnGhost}>Copy all</button>
        <button onClick={onDone} className={btnPrimary}>Done</button>
      </div>
    </div>
  );
}

// Last known list, shown while the current one loads. Fetched again on every
// open, so a type added or switched off meanwhile appears without a refresh.
let _typesCache: AccountTypeOption[] | null = null;
export function useAccountTypes(open: boolean) {
  const [types, setTypes] = useState<AccountTypeOption[]>(_typesCache ?? []);
  useEffect(() => {
    if (!open) return;
    adminApi.get<{ items: AccountTypeOption[] }>('/users/account-type-options')
      .then((r) => { _typesCache = r.items || []; setTypes(_typesCache); })
      .catch((e) => toast.error(errText(e)));
  }, [open]);
  return types;
}

function TypeAndLeverage({ types, isDemo, setIsDemo, groupId, setGroupId, leverage, setLeverage }: {
  types: AccountTypeOption[]; isDemo: boolean; setIsDemo: (v: boolean) => void;
  groupId: string; setGroupId: (v: string) => void; leverage: string; setLeverage: (v: string) => void;
}) {
  const list = types.filter((t) => t.is_demo === isDemo);
  const sel = list.find((t) => t.id === groupId);
  useEffect(() => {
    if (!list.find((t) => t.id === groupId)) setGroupId(list[0]?.id ?? '');
  }, [isDemo, types]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="grid grid-cols-3 gap-3">
      <div>
        <label className={labelCls}>Account</label>
        <select className={inputCls} value={isDemo ? 'demo' : 'live'} onChange={(e) => setIsDemo(e.target.value === 'demo')}>
          <option value="live">Live</option>
          <option value="demo">Demo</option>
        </select>
      </div>
      <div>
        <label className={labelCls}>Account type</label>
        <select className={inputCls} value={groupId} onChange={(e) => setGroupId(e.target.value)}>
          {list.length === 0 && <option value="">No {isDemo ? 'demo' : 'live'} types</option>}
          {list.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
        </select>
      </div>
      <div>
        <label className={labelCls}>Leverage 1:{sel ? `(max ${sel.max_leverage})` : ''}</label>
        <input className={inputCls} type="number" min={1} max={sel?.max_leverage} placeholder={sel ? String(Math.min(sel.leverage_default, sel.max_leverage)) : '100'}
          value={leverage} onChange={(e) => setLeverage(e.target.value)} />
      </div>
    </div>
  );
}

// ─── New client ──────────────────────────────────────────────────────────

interface CreateClientResult {
  user_id: string; email: string; login_password: string; account_number: string; account_type: string;
  leverage: number; is_demo: boolean; balance: number; master_password: string; investor_password: string;
}

export function NewClientModal({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated?: () => void }) {
  const types = useAccountTypes(open);
  const [f, setF] = useState({ first_name: '', last_name: '', email: '', phone: '', country: '', password: '' });
  const [isDemo, setIsDemo] = useState(false);
  const [groupId, setGroupId] = useState('');
  const [leverage, setLeverage] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<CreateClientResult | null>(null);

  const reset = () => {
    setF({ first_name: '', last_name: '', email: '', phone: '', country: '', password: '' });
    setIsDemo(false); setLeverage(''); setResult(null);
  };
  const close = () => { reset(); onClose(); };

  const submit = async () => {
    if (!f.first_name.trim() || !f.email.trim() || !groupId) {
      toast.error('First name, email and account type are required');
      return;
    }
    setBusy(true);
    try {
      const r = await adminApi.post<CreateClientResult>('/users', {
        ...f,
        first_name: f.first_name.trim(), last_name: f.last_name.trim(), email: f.email.trim(),
        phone: f.phone.trim() || null, country: f.country.trim() || null, password: f.password || null,
        account_group_id: groupId, leverage: leverage ? parseInt(leverage, 10) : null, is_demo: isDemo,
      });
      setResult(r);
      toast.success(`Client created — account ${r.account_number}`);
      onCreated?.();
    } catch (e) {
      toast.error(errText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <ModalShell open={open} onClose={close} title={result ? 'Client created' : 'New client'} wide>
      {result ? (
        <SecretsPanel onDone={close} rows={[
          { label: 'Email (login)', value: result.email },
          { label: 'Login password', value: result.login_password },
          { label: `${result.is_demo ? 'Demo' : 'Live'} account (${result.account_type}, 1:${result.leverage})`, value: result.account_number },
          { label: 'Master (trading) password', value: result.master_password },
          { label: 'Investor (read-only) password', value: result.investor_password },
        ]} />
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <div><label className={labelCls}>First name *</label><input className={inputCls} value={f.first_name} onChange={(e) => setF({ ...f, first_name: e.target.value })} /></div>
            <div><label className={labelCls}>Last name</label><input className={inputCls} value={f.last_name} onChange={(e) => setF({ ...f, last_name: e.target.value })} /></div>
            <div><label className={labelCls}>Email *</label><input className={inputCls} type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></div>
            <div><label className={labelCls}>Phone</label><input className={inputCls} value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} /></div>
            <div><label className={labelCls}>Country</label><input className={inputCls} value={f.country} onChange={(e) => setF({ ...f, country: e.target.value })} /></div>
            <div>
              <label className={labelCls}>Login password (empty = generate)</label>
              <input className={inputCls} type="text" autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />
            </div>
          </div>
          <TypeAndLeverage types={types} isDemo={isDemo} setIsDemo={setIsDemo} groupId={groupId} setGroupId={setGroupId} leverage={leverage} setLeverage={setLeverage} />
          <p className="text-xxs text-text-tertiary">
            The client can log in straight away (email marked verified). A trading account is opened with its own master and
            investor passwords. {isDemo ? 'Demo accounts start with $10,000.' : 'Live accounts start at $0 — add funds after.'}
          </p>
          <div className="flex justify-end gap-2">
            <button onClick={close} className={btnGhost}>Cancel</button>
            <button onClick={submit} disabled={busy} className={btnPrimary}>{busy && <Loader2 size={14} className="animate-spin" />}Create client</button>
          </div>
        </div>
      )}
    </ModalShell>
  );
}

// ─── Add trading account ─────────────────────────────────────────────────

export function AddAccountModal({ open, onClose, userId, onDone }: { open: boolean; onClose: () => void; userId: string; onDone?: () => void }) {
  const types = useAccountTypes(open);
  const [isDemo, setIsDemo] = useState(false);
  const [groupId, setGroupId] = useState('');
  const [leverage, setLeverage] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ account_number: string; account_type: string; leverage: number; is_demo: boolean; master_password: string; investor_password: string } | null>(null);
  const close = () => { setResult(null); setLeverage(''); onClose(); };
  const submit = async () => {
    if (!groupId) { toast.error('Choose an account type'); return; }
    setBusy(true);
    try {
      const r = await adminApi.post<typeof result & object>(`/users/${userId}/accounts`, {
        account_group_id: groupId, leverage: leverage ? parseInt(leverage, 10) : null, is_demo: isDemo,
      });
      setResult(r);
      toast.success(`Account ${r.account_number} opened`);
      onDone?.();
    } catch (e) {
      toast.error(errText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <ModalShell open={open} onClose={close} title={result ? 'Trading account opened' : 'Open trading account'}>
      {result ? (
        <SecretsPanel onDone={close} rows={[
          { label: `${result.is_demo ? 'Demo' : 'Live'} account (${result.account_type}, 1:${result.leverage})`, value: result.account_number },
          { label: 'Master (trading) password', value: result.master_password },
          { label: 'Investor (read-only) password', value: result.investor_password },
        ]} />
      ) : (
        <div className="space-y-4">
          <TypeAndLeverage types={types} isDemo={isDemo} setIsDemo={setIsDemo} groupId={groupId} setGroupId={setGroupId} leverage={leverage} setLeverage={setLeverage} />
          <div className="flex justify-end gap-2">
            <button onClick={close} className={btnGhost}>Cancel</button>
            <button onClick={submit} disabled={busy} className={btnPrimary}>{busy && <Loader2 size={14} className="animate-spin" />}Open account</button>
          </div>
        </div>
      )}
    </ModalShell>
  );
}

// ─── Set new password ────────────────────────────────────────────────────

export function ResetPasswordModal({ open, onClose, userId, accounts, defaultTarget, defaultAccountId }: {
  open: boolean; onClose: () => void; userId: string; accounts: ClientAccountLite[];
  defaultTarget?: 'login' | 'master' | 'investor'; defaultAccountId?: string;
}) {
  const [target, setTarget] = useState<'login' | 'master' | 'investor'>(defaultTarget ?? 'login');
  const [accountId, setAccountId] = useState(defaultAccountId ?? '');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ target: string; account_number: string | null; password: string } | null>(null);
  useEffect(() => {
    if (open) {
      setTarget(defaultTarget ?? 'login');
      setAccountId(defaultAccountId ?? accounts[0]?.id ?? '');
      setPassword(''); setResult(null);
    }
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const close = () => { setResult(null); setPassword(''); onClose(); };
  const submit = async () => {
    if (target !== 'login' && !accountId) { toast.error('Choose the trading account'); return; }
    setBusy(true);
    try {
      const r = await adminApi.post<{ target: string; account_number: string | null; password: string }>(`/users/${userId}/reset-password`, {
        target, account_id: target === 'login' ? null : accountId, password: password || null,
      });
      setResult(r);
      toast.success('Password changed');
    } catch (e) {
      toast.error(errText(e));
    } finally {
      setBusy(false);
    }
  };
  const what = { login: 'Login password', master: 'Master (trading) password', investor: 'Investor (read-only) password' } as const;
  return (
    <ModalShell open={open} onClose={close} title={result ? 'New password set' : 'Set new password'}>
      {result ? (
        <SecretsPanel onDone={close} rows={[
          ...(result.account_number ? [{ label: 'Trading account', value: result.account_number }] : []),
          { label: what[result.target as keyof typeof what] ?? 'Password', value: result.password },
        ]} />
      ) : (
        <div className="space-y-4">
          <div>
            <label className={labelCls}>Which password</label>
            <select className={inputCls} value={target} onChange={(e) => setTarget(e.target.value as typeof target)}>
              <option value="login">Login password (web portal)</option>
              <option value="master">Trading account — master password</option>
              <option value="investor">Trading account — investor password</option>
            </select>
          </div>
          {target !== 'login' && (
            <div>
              <label className={labelCls}>Trading account</label>
              <select className={inputCls} value={accountId} onChange={(e) => setAccountId(e.target.value)}>
                {accounts.map((a) => <option key={a.id} value={a.id}>{a.account_number}{a.is_demo ? ' (demo)' : ''}{a.account_type ? ` — ${a.account_type}` : ''}</option>)}
              </select>
            </div>
          )}
          <div>
            <label className={labelCls}>New password (empty = generate a strong one)</label>
            <input className={inputCls} type="text" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
          </div>
          <p className="text-xxs text-text-tertiary">
            {target === 'login'
              ? 'The client is signed out everywhere and gets a "password changed" email.'
              : 'Desktop terminal sessions opened with the old password are closed.'}
          </p>
          <div className="flex justify-end gap-2">
            <button onClick={close} className={btnGhost}>Cancel</button>
            <button onClick={submit} disabled={busy} className={btnPrimary}>{busy && <Loader2 size={14} className="animate-spin" />}Set password</button>
          </div>
        </div>
      )}
    </ModalShell>
  );
}

// ─── Change account type ─────────────────────────────────────────────────

export function ChangeGroupModal({ open, onClose, userId, account, onDone }: {
  open: boolean; onClose: () => void; userId: string; account: ClientAccountLite | null; onDone?: () => void;
}) {
  const types = useAccountTypes(open);
  const [groupId, setGroupId] = useState('');
  const [busy, setBusy] = useState(false);
  const list = types.filter((t) => t.is_demo === !!account?.is_demo);
  useEffect(() => {
    if (open) setGroupId(account?.account_group_id ?? '');
  }, [open, account?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!account) return null;
  const submit = async () => {
    if (!groupId || groupId === account.account_group_id) { toast.error('Choose a different account type'); return; }
    setBusy(true);
    try {
      const r = await adminApi.put<{ account_type: string; old_account_type: string | null; leverage: number; note?: string | null }>(
        `/users/${userId}/accounts/${account.id}/group`, { account_group_id: groupId });
      toast.success(`${account.account_number}: ${r.old_account_type ?? '—'} → ${r.account_type}${r.note ? ` (${r.note})` : ''}`);
      onDone?.();
      onClose();
    } catch (e) {
      toast.error(errText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <ModalShell open={open} onClose={onClose} title={`Change account type — ${account.account_number}`}>
      <div className="space-y-4">
        <div>
          <label className={labelCls}>Current: {account.account_type ?? '—'}{account.leverage ? `, 1:${account.leverage}` : ''}</label>
          <select className={inputCls} value={groupId} onChange={(e) => setGroupId(e.target.value)}>
            <option value="">Choose…</option>
            {list.map((t) => <option key={t.id} value={t.id}>{t.name} (max 1:{t.max_leverage})</option>)}
          </select>
        </div>
        <p className="text-xxs text-text-tertiary">
          Spread, commission and swap of the new type apply to new trades straight away. If the account&apos;s leverage is above
          the new type&apos;s maximum, it is lowered to that maximum.
        </p>
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className={btnGhost}>Cancel</button>
          <button onClick={submit} disabled={busy} className={btnPrimary}>{busy && <Loader2 size={14} className="animate-spin" />}Change type</button>
        </div>
      </div>
    </ModalShell>
  );
}
