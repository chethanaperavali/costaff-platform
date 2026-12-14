'use client';
import { useEffect, useState } from 'react';
import { createClient } from '@supabase/supabase-js';
import { useRouter } from 'next/navigation';

let authClient = null;
const authConfigured = Boolean(process.env.NEXT_PUBLIC_SUPABASE_URL && process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY);
function supabase() {
  if (!authClient) authClient = createClient(process.env.NEXT_PUBLIC_SUPABASE_URL, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY);
  return authClient;
}

export default function AccountSetup() {
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const [checking, setChecking] = useState(true);
  const [password, setPassword] = useState('');
  const [confirm, setConfirm] = useState('');
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const [recovery, setRecovery] = useState(false);

  useEffect(() => {
    let live = true;
    setRecovery(new URLSearchParams(window.location.search).get('flow') === 'recovery');
    if (!authConfigured) {
      setError('Configure Supabase in frontend/.env.local before using account links.');
      setChecking(false);
      return () => { live = false; };
    }
    supabase().auth.getSession().then(({ data }) => {
      if (live) { setReady(Boolean(data.session)); setChecking(false); }
    });
    const { data: { subscription } } = supabase().auth.onAuthStateChange((_event, session) => {
      if (live) { setReady(Boolean(session)); setChecking(false); }
    });
    return () => { live = false; subscription.unsubscribe(); };
  }, []);

  async function savePassword(event) {
    event.preventDefault();
    setError('');
    if (!authConfigured) { setError('Configure Supabase before using account links.'); return; }
    if (password.length < 12) { setError('Use at least 12 characters.'); return; }
    if (password !== confirm) { setError('The passwords do not match.'); return; }
    setSaving(true);
    const { error: updateError } = await supabase().auth.updateUser({ password });
    setSaving(false);
    if (updateError) { setError(updateError.message); return; }
    router.replace('/expenses');
  }

  return (
    <main className="login">
      <section className="login-card">
        <div className="login-brand">
          <img src="/costaff-logo.png" alt="CoStaff Global" />
          <span>EXPENSE WORKSPACE</span>
        </div>
        <h1>{recovery ? 'Reset your password' : 'Finish setting up your account'}</h1>
        <p>Choose a private password to access your CoStaff workspace.</p>
        {checking ? (
          <p>Checking your secure link…</p>
        ) : !authConfigured ? (
          <div className="error">{error}</div>
        ) : !ready ? (
          <div className="error">This secure link is invalid, expired, or already used. Ask your manager to generate a new link.</div>
        ) : (
          <form onSubmit={savePassword}>
            <label>
              New password
              <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} minLength={12} autoComplete="new-password" required />
            </label>
            <label>
              Confirm password
              <input type="password" value={confirm} onChange={(e) => setConfirm(e.target.value)} minLength={12} autoComplete="new-password" required />
            </label>
            {error && <div className="error">{error}</div>}
            <button disabled={saving}>{saving ? 'Saving…' : 'Set password'}</button>
          </form>
        )}
      </section>
    </main>
  );
}
