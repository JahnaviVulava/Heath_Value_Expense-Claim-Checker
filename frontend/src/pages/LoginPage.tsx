import { useState, type FormEvent } from 'react'
import { LogIn, ShieldCheck } from 'lucide-react'
import { appConfig } from '../config'
import { useAuth } from '../auth/AuthContext'
import { Brand } from '../components/Brand'

export function LoginPage({ onActivated }: { onActivated?: () => void }) {
  const { login } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!email.trim() || !password) { setError('Enter your email and password.'); return }
    setBusy(true); setError('')
    try { await login(email.trim(), password) }
    catch (reason) { setError(reason instanceof Error ? reason.message : 'Sign-in failed. Check your credentials and try again.') }
    finally { setBusy(false); setPassword('') }
  }
  return <main className="grid min-h-screen place-items-center bg-slate-100 px-4 py-10">
    <section className="panel-card w-full max-w-md p-6 shadow-lg sm:p-8">
      <div className="mb-8"><Brand/></div>
      <div className="mb-6 flex h-12 w-12 items-center justify-center rounded-2xl bg-brand-50 text-brand-700"><ShieldCheck size={26}/></div>
      <h1 className="text-2xl font-extrabold text-slate-950">Sign in</h1>
      <p className="mt-2 text-sm text-slate-600">Use your provisioned company account to continue.</p>
      {onActivated && <p role="status" className="mt-4 rounded-xl bg-emerald-50 p-3 text-sm text-emerald-800">Account activated. You can now sign in.</p>}
      {!appConfig.apiBaseUrl && <p role="alert" className="mt-5 rounded-xl bg-amber-50 p-3 text-sm text-amber-900">Authentication service is not configured. Set VITE_API_BASE_URL and rebuild.</p>}
      <form className="mt-6 space-y-4" onSubmit={submit}>
        <div><label htmlFor="login-email" className="field-label">Email</label><input id="login-email" type="email" autoComplete="username" required value={email} onChange={event => setEmail(event.target.value)} className="field-control"/></div>
        <div><label htmlFor="login-password" className="field-label">Password</label><input id="login-password" type="password" autoComplete="current-password" required value={password} onChange={event => setPassword(event.target.value)} className="field-control"/></div>
        {error && <p role="alert" className="rounded-xl bg-rose-50 p-3 text-sm text-rose-800">{error}</p>}
        <button className="primary-button w-full" disabled={busy || !appConfig.apiBaseUrl}>{busy ? 'Signing in…' : <><LogIn size={17}/>Sign in</>}</button>
      </form>
      <p className="mt-5 text-xs text-slate-500">Accounts are created by your organization. There is no public registration.</p>
    </section>
  </main>
}
