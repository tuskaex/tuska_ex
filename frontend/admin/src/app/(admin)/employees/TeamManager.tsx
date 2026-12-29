'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { adminApi } from '@/lib/api';
import { cn } from '@/lib/utils';
import { Check, Copy, KeyRound, Loader2, Pencil, Plus, RefreshCw, UserCog } from 'lucide-react';
import toast from 'react-hot-toast';
import { PERMISSION_GROUPS } from '../sub-admins/permissions';

interface Member {
  id: string;
  email: string;
  first_name: string | null;
  last_name: string | null;
  is_active: boolean;
  permissions: string[];
  created_at: string | null;
}

const input = 'w-full text-xs py-1.5 px-2 bg-bg-input border border-border-primary rounded-md';

/** A sub-broker's own team: staff who sign in to this panel with the
 *  permissions given here (never more than the sub-broker holds). */
export default function TeamManager() {
  const [members, setMembers] = useState<Member[]>([]);
  const [grantable, setGrantable] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [editing, setEditing] = useState<Member | 'new' | null>(null);
  const [form, setForm] = useState({ first_name: '', last_name: '', email: '', password: '' });
  const [perms, setPerms] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [secret, setSecret] = useState<{ email: string; password: string } | null>(null);
  const [copied, setCopied] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await adminApi.get<{ items: Member[]; grantable_permissions: string[] }>('/team');
      setMembers(res.items);
      setGrantable(res.grantable_permissions);
    } catch (e: any) {
      toast.error(e.message || 'Failed to load your team');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  // Only sections the sub-broker can actually pass on.
  const groups = useMemo(
    () => PERMISSION_GROUPS.filter((g) => g.perms.length > 0 && g.perms.every((p) => grantable.includes(p))),
    [grantable],
  );

  const openNew = () => {
    setEditing('new');
    setForm({ first_name: '', last_name: '', email: '', password: '' });
    setPerms([]);
  };
  const openEdit = (m: Member) => {
    setEditing(m);
    setForm({ first_name: m.first_name || '', last_name: m.last_name || '', email: m.email, password: '' });
    setPerms(m.permissions);
  };
  const toggle = (groupPerms: string[]) => {
    const on = groupPerms.every((p) => perms.includes(p));
    setPerms(on ? perms.filter((p) => !groupPerms.includes(p)) : Array.from(new Set([...perms, ...groupPerms])));
  };

  const save = async () => {
    if (!form.first_name.trim()) { toast.error('Name is required'); return; }
    setSaving(true);
    try {
      if (editing === 'new') {
        if (!form.email.trim()) { toast.error('Email is required'); setSaving(false); return; }
        const res = await adminApi.post<Member & { password: string }>('/team', {
          email: form.email.trim(), first_name: form.first_name.trim(), last_name: form.last_name.trim(),
          password: form.password || null, permissions: perms,
        });
        setSecret({ email: res.email, password: res.password });
        toast.success('Team member added');
      } else if (editing) {
        await adminApi.put(`/team/${editing.id}`, {
          first_name: form.first_name.trim(), last_name: form.last_name.trim(), permissions: perms,
        });
        toast.success('Team member updated');
      }
      setEditing(null);
      load();
    } catch (e: any) {
      toast.error(e.message || 'Failed to save');
    } finally {
      setSaving(false);
    }
  };

  const setActive = async (m: Member, active: boolean) => {
    try {
      await adminApi.put(`/team/${m.id}`, { is_active: active });
      toast.success(active ? 'Access restored' : 'Access removed');
      load();
    } catch (e: any) {
      toast.error(e.message || 'Failed to update');
    }
  };

  const resetPassword = async (m: Member) => {
    try {
      const res = await adminApi.post<{ password: string }>(`/team/${m.id}/reset-password`, {});
      setSecret({ email: m.email, password: res.password });
    } catch (e: any) {
      toast.error(e.message || 'Failed to reset password');
    }
  };

  const labelsFor = (p: string[]) =>
    groups.filter((g) => g.perms.every((x) => p.includes(x))).map((g) => g.label);

  return (
    <>
      <div className="p-6 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-lg font-semibold text-text-primary">Team</h1>
            <p className="text-xxs text-text-tertiary mt-0.5">
              Staff who sign in to your admin panel. They see only your clients and can never have more access than you.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button onClick={openNew} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium bg-accent/15 text-accent border border-accent/30 hover:bg-accent/25 transition-fast">
              <Plus size={14} /> Add team member
            </button>
            <button onClick={load} className="p-1.5 rounded-md border border-border-primary text-text-secondary hover:bg-bg-hover transition-fast">
              <RefreshCw size={14} />
            </button>
          </div>
        </div>

        <div className="bg-bg-secondary border border-border-primary rounded-md p-4">
          {loading ? (
            <div className="flex items-center justify-center py-12"><Loader2 size={20} className="animate-spin text-text-tertiary" /></div>
          ) : members.length === 0 ? (
            <div className="text-center text-xs text-text-tertiary py-12">No team members yet.</div>
          ) : (
            <div className="border border-border-primary rounded-md overflow-x-auto">
              <table className="w-full min-w-[760px]">
                <thead>
                  <tr className="border-b border-border-primary bg-bg-tertiary/40">
                    {['Member', 'Access', 'Status', 'Actions'].map((h) => (
                      <th key={h} className={cn('text-left px-4 py-2.5 text-xxs font-medium text-text-tertiary uppercase tracking-wide', h === 'Actions' && 'text-right')}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {members.map((m) => (
                    <tr key={m.id} className="border-b border-border-primary/50 hover:bg-bg-hover transition-fast">
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-1.5">
                          <UserCog size={12} className="text-accent" />
                          <span className="text-xs text-text-primary">{`${m.first_name || ''} ${m.last_name || ''}`.trim() || m.email}</span>
                        </div>
                        <p className="text-xxs text-text-tertiary">{m.email}</p>
                      </td>
                      <td className="px-4 py-2.5 text-xxs text-text-secondary">{labelsFor(m.permissions).join(', ') || 'No access'}</td>
                      <td className="px-4 py-2.5">
                        <span className={cn('inline-flex px-1.5 py-0.5 rounded-sm text-xxs font-medium', m.is_active ? 'bg-success/15 text-success' : 'bg-text-tertiary/15 text-text-tertiary')}>
                          {m.is_active ? 'Active' : 'No access'}
                        </span>
                      </td>
                      <td className="px-4 py-2.5">
                        <div className="flex justify-end gap-1.5">
                          <button onClick={() => openEdit(m)} className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xxs font-medium text-text-secondary border border-border-primary hover:bg-bg-hover transition-fast"><Pencil size={12} /> Edit</button>
                          <button onClick={() => resetPassword(m)} className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xxs font-medium text-text-secondary border border-border-primary hover:bg-bg-hover transition-fast"><KeyRound size={12} /> Reset password</button>
                          <button onClick={() => setActive(m, !m.is_active)} className={cn('inline-flex items-center gap-1 px-2.5 py-1 rounded-md text-xxs font-medium border transition-fast', m.is_active ? 'text-danger border-danger/30 hover:bg-danger/10' : 'text-success border-success/30 hover:bg-success/10')}>
                            {m.is_active ? 'Remove access' : 'Restore access'}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {editing && (
        <div className="fixed inset-0 z-50 bg-bg-base/70 flex items-center justify-center p-4" onClick={() => setEditing(null)}>
          <div className="bg-bg-secondary border border-border-primary rounded-md shadow-modal w-full max-w-xl" onClick={(e) => e.stopPropagation()}>
            <div className="px-5 py-4 border-b border-border-primary">
              <h3 className="text-sm font-semibold text-text-primary">{editing === 'new' ? 'Add team member' : 'Edit team member'}</h3>
            </div>
            <div className="px-5 py-4 space-y-3 max-h-[65vh] overflow-y-auto">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xxs text-text-tertiary mb-1">First name</label>
                  <input value={form.first_name} onChange={(e) => setForm({ ...form, first_name: e.target.value })} className={input} />
                </div>
                <div>
                  <label className="block text-xxs text-text-tertiary mb-1">Last name</label>
                  <input value={form.last_name} onChange={(e) => setForm({ ...form, last_name: e.target.value })} className={input} />
                </div>
              </div>
              {editing === 'new' && (
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xxs text-text-tertiary mb-1">Email (used to sign in)</label>
                    <input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} className={input} />
                  </div>
                  <div>
                    <label className="block text-xxs text-text-tertiary mb-1">Password (empty = generate)</label>
                    <input type="text" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} className={input} placeholder="min 8 characters" />
                  </div>
                </div>
              )}
              <div>
                <p className="text-xxs text-text-tertiary mb-1.5">Access</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                  {groups.map((g) => {
                    const on = g.perms.every((p) => perms.includes(p));
                    return (
                      <label key={g.key} className={cn('flex items-start gap-2 p-2 rounded-md border cursor-pointer text-xs', on ? 'border-accent/40 bg-accent/5' : 'border-border-primary')}>
                        <input type="checkbox" checked={on} onChange={() => toggle(g.perms)} className="mt-0.5" />
                        <span>
                          <span className="text-text-primary">{g.label}</span>
                          {g.hint && <span className="block text-xxs text-text-tertiary">{g.hint}</span>}
                        </span>
                      </label>
                    );
                  })}
                </div>
              </div>
            </div>
            <div className="px-5 py-3 border-t border-border-primary flex justify-end gap-2">
              <button onClick={() => setEditing(null)} className="px-3 py-1.5 rounded-md text-xs text-text-secondary border border-border-primary hover:bg-bg-hover transition-fast">Close</button>
              <button onClick={save} disabled={saving} className="px-3 py-1.5 rounded-md text-xs font-medium bg-accent/15 text-accent border border-accent/30 hover:bg-accent/25 transition-fast disabled:opacity-50">
                {saving ? 'Saving…' : editing === 'new' ? 'Add member' : 'Save changes'}
              </button>
            </div>
          </div>
        </div>
      )}

      {secret && (
        <div className="fixed inset-0 z-50 bg-bg-base/70 flex items-center justify-center p-4" onClick={() => setSecret(null)}>
          <div className="bg-bg-secondary border border-border-primary rounded-md shadow-modal w-full max-w-md" onClick={(e) => e.stopPropagation()}>
            <div className="px-5 py-4 border-b border-border-primary">
              <h3 className="text-sm font-semibold text-text-primary">Sign-in details</h3>
            </div>
            <div className="px-5 py-4 space-y-2 text-xs">
              <p className="text-text-secondary">Share these with {secret.email}. The password is shown only once.</p>
              <div className="flex items-center gap-2">
                <code className="flex-1 px-2 py-1.5 rounded bg-bg-input border border-border-primary font-mono">{secret.password}</code>
                <button
                  onClick={async () => {
                    try { await navigator.clipboard.writeText(secret.password); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch { /* ignore */ }
                  }}
                  className="p-1.5 rounded-md border border-border-primary text-text-secondary hover:bg-bg-hover"
                >
                  {copied ? <Check size={14} /> : <Copy size={14} />}
                </button>
              </div>
            </div>
            <div className="px-5 py-3 border-t border-border-primary flex justify-end">
              <button onClick={() => setSecret(null)} className="px-3 py-1.5 rounded-md text-xs text-text-secondary border border-border-primary hover:bg-bg-hover transition-fast">Done</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
