import { useState, type FormEvent } from 'react'
import { KeyRound } from 'lucide-react'
import { useAuth } from '../auth/AuthContext'
import { Brand } from '../components/Brand'

export function ActivatePage({ token, onComplete }: { token: string; onComplete: () => void }) {
  const { activate } = useAuth()
  const [password, setPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [error, setError] = useState('')
  const [complete, setComplete] = useState(false)
  const [busy, setBusy] = useState(false)
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!token) { setError('The activation link is missing its token. Ask your administrator for a new link.'); return }
    if (new TextEncoder().encode(password).length < 8) { setError('Password must contain at least 8 characters.'); return }
    if (new TextEncoder().encode(password).length > 1024) { setError('Password exceeds the supported length.'); return }
    if (password !== confirmation) { setError('The passwords do not match.'); return }
    setBusy(true); setError('')
    try { await activate(token, password); setComplete(true); setPassword(''); setConfirmation(''); onComplete() }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Activation failed. Ask your administrator for a new link.') }
    finally { setBusy(false) }
  }
  return <main className="grid min-h-screen place-items-center bg-slate-100 px-4 py-10">
    <section className="panel-card w-full max-w-md p-6 shadow-lg sm:p-8"><div className="mb-8"><Brand/></div>
      <div className="mb-6 flex h-12 w-12 items-center justify-center rounded-2xl bg-brand-50 text-brand-700"><KeyRound size={25}/></div>
      <h1 className="text-2xl font-extrabold text-slate-950">Activate your account</h1>
      {complete ? <div className="mt-5"><p role="status" className="rounded-xl bg-emerald-50 p-4 text-sm text-emerald-800">Your account is ready. Sign in with your new password.</p><button className="primary-button mt-5 w-full" onClick={onComplete}>Continue to sign in</button></div> : <>
        <p className="mt-2 text-sm text-slate-600">Set a password for your organization account.</p>
        <form className="mt-6 space-y-4" onSubmit={submit}>
          <div><label htmlFor="activation-password" className="field-label">New password</label><input id="activation-password" type="password" autoComplete="new-password" required minLength={8} value={password} onChange={event => setPassword(event.target.value)} className="field-control"/><p className="mt-1 text-xs text-slate-500">At least 8 characters.</p></div>
          <div><label htmlFor="activation-confirm" className="field-label">Confirm password</label><input id="activation-confirm" type="password" autoComplete="new-password" required value={confirmation} onChange={event => setConfirmation(event.target.value)} className="field-control"/></div>
          {error && <p role="alert" className="rounded-xl bg-rose-50 p-3 text-sm text-rose-800">{error}</p>}
          <button className="primary-button w-full" disabled={busy}>{busy ? 'Activating…' : 'Set password'}</button>
        </form>
      </>}
    </section>
  </main>
}
