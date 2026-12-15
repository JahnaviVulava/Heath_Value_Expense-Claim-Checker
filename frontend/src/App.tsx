import { useCallback, useEffect, useMemo, useState } from 'react'
import { AboutPage } from './pages/AboutPage'
import { DashboardPage } from './pages/DashboardPage'
import { HistoryPage } from './pages/HistoryPage'
import { SubmitClaimPage } from './pages/SubmitClaimPage'
import { ResultPage } from './pages/ResultPage'
import { LoginPage } from './pages/LoginPage'
import { ActivatePage } from './pages/ActivatePage'
import { AccessDenied } from './components/AccessDenied'
import { Sidebar } from './components/Sidebar'
import { AuthProvider, useAuth } from './auth/AuthContext'
import { getApiHealth } from './api/client.mjs'
import { appConfig } from './config'
import { canAccessPage, hasRecognizedRole } from './auth/roles.mjs'
import { clearClaimHistory, loadClaimHistory, saveClaimResult } from './storage/claimHistory.mjs'
import type { ClaimInput, ClaimResult, LocalClaimRecord, NavigationPage, Page } from './types'

function pathPage(pathname: string): Page {
  const name = pathname.replace(/^\/+|\/+$/g, '')
  if (name === 'submit' || name === 'history' || name === 'about' || name === 'result') return name
  return 'dashboard'
}
function pathFor(page: Page) { return page === 'dashboard' ? '/' : `/${page}` }

export default function App() {
  return <AuthProvider><AuthenticatedApp/></AuthProvider>
}

function AuthenticatedApp() {
  const { status, profile, logout, submitClaim, getClaimAIExplanation } = useAuth()
  const [page, setPage] = useState<Page>(() => typeof window === 'undefined' ? 'dashboard' : pathPage(window.location.pathname))
  const [activationToken, setActivationToken] = useState('')
  const [activationComplete, setActivationComplete] = useState(false)
  const [entries, setEntries] = useState<LocalClaimRecord[]>([])
  const [storageAvailable, setStorageAvailable] = useState(true)
  const [health, setHealth] = useState<'checking'|'online'|'offline'>('checking')
  const [healthLoading, setHealthLoading] = useState(false)
  const [result, setResult] = useState<ClaimResult|null>(null)
  const [submittedClaim, setSubmittedClaim] = useState<ClaimInput|null>(null)
  const [storageWarning, setStorageWarning] = useState(false)
  const [signOutError, setSignOutError] = useState('')
  const roles = profile?.membership.roles || []
  const employeeId = roles.includes('EMPLOYEE') ? profile?.membership.employee_id || '' : ''
  const membershipId = hasRecognizedRole(roles) ? profile?.membership.id || '' : ''
  const employeeEntries = useMemo(() => employeeId && membershipId ? entries.filter(entry => entry.membership_id === membershipId && entry.employee_id === employeeId) : [], [entries, employeeId, membershipId])

  useEffect(() => {
    const params = new URLSearchParams(window.location.search)
    if (window.location.pathname.replace(/\/+$/, '') === '/activate') {
      setActivationToken(params.get('activation_token') || '')
      // Remove the one-time secret from the address bar/history as soon as it is read.
      window.history.replaceState({}, '', '/activate')
    }
    const syncPage = () => setPage(pathPage(window.location.pathname))
    window.addEventListener('popstate', syncPage)
    return () => window.removeEventListener('popstate', syncPage)
  }, [])

  useEffect(() => {
    if (typeof window === 'undefined') return
    const currentPath = window.location.pathname.replace(/\/+$/, '') || '/'
    if (status === 'unauthenticated' && currentPath !== '/activate' && currentPath !== '/login') {
      window.history.replaceState({}, '', `/login?returnTo=${encodeURIComponent(pathFor(page))}`)
    }
    if (status === 'authenticated' && currentPath === '/login') {
      const destination = new URLSearchParams(window.location.search).get('returnTo') || '/'
      const nextPage = pathPage(destination)
      setPage(nextPage)
      window.history.replaceState({}, '', pathFor(nextPage))
    }
  }, [status, page])

  const refreshHistory = useCallback(() => {
    const loaded = loadClaimHistory(undefined, membershipId)
    setEntries(loaded.entries); setStorageAvailable(loaded.available)
  }, [membershipId])
  const checkHealth = useCallback(async () => {
    setHealthLoading(true)
    try { await getApiHealth({baseUrl:appConfig.apiBaseUrl}); setHealth('online') }
    catch { setHealth('offline') }
    finally { setHealthLoading(false) }
  }, [])
  useEffect(()=>{ refreshHistory(); void checkHealth() },[refreshHistory,checkHealth])
  useEffect(()=>{ const id=window.setInterval(()=>void checkHealth(),60000); return ()=>window.clearInterval(id) },[checkHealth])

  const navigate = (next: NavigationPage) => {
    window.history.pushState({}, '', pathFor(next))
    setPage(next)
  }
  const navigateResult = () => {
    window.history.pushState({}, '', pathFor('result'))
    setPage('result')
  }
  const onResult = (next:ClaimResult, claim:ClaimInput) => {
    setResult(next); setSubmittedClaim(claim)
    const saved=saveClaimResult(next,claim,membershipId)
    setStorageWarning(!saved.saved)
    if (!saved.saved) setStorageAvailable(false)
    refreshHistory(); navigateResult()
  }
  const openEntry = (entry:LocalClaimRecord) => { setResult(entry); setSubmittedClaim(null); navigateResult() }
  const clearHistory = () => { const ok=clearClaimHistory(undefined, membershipId); if(ok)refreshHistory(); return ok }
  const permitted = canAccessPage(roles, page)
  const finishActivation = () => {
    setActivationToken(''); setActivationComplete(true)
    window.history.replaceState({}, '', '/login')
  }
  const onLogout = async () => {
    setSignOutError('')
    try { await logout(); window.history.replaceState({}, '', '/login') }
    catch (reason) { setSignOutError(reason instanceof Error ? reason.message : 'Could not sign out. Please retry.') }
  }

  if (typeof window !== 'undefined' && window.location.pathname.replace(/\/+$/, '') === '/activate' && status !== 'authenticated') {
    return <ActivatePage token={activationToken} onComplete={finishActivation}/>
  }
  if (status === 'loading') return <main className="grid min-h-screen place-items-center bg-slate-100" role="status"><p className="rounded-xl bg-white px-5 py-4 text-sm font-medium text-slate-700 shadow">Restoring your session…</p></main>
  if (status === 'unauthenticated') return <LoginPage onActivated={activationComplete ? () => setActivationComplete(false) : undefined}/>

  return <div className="min-h-screen bg-slate-100 md:flex">
    <Sidebar page={page} onNavigate={navigate} health={health} roles={roles} email={profile?.user.email || ''} onLogout={()=>void onLogout()}/>
    <main className="min-w-0 flex-1 px-4 pb-8 pt-5 sm:px-7 sm:pt-7 lg:px-10 lg:pt-9"><div className="mx-auto max-w-[1440px]">
      {signOutError && <p role="alert" className="mb-4 rounded-xl bg-rose-50 p-3 text-sm text-rose-800">{signOutError}</p>}
      {!permitted && <AccessDenied onBack={()=>navigate('dashboard')}/>}
      {permitted && page==='dashboard'&&<DashboardPage entries={employeeEntries} health={health} healthLoading={healthLoading} onRefresh={()=>void checkHealth()} onNavigate={navigate} onOpen={openEntry}/>}
      {permitted && page==='submit'&&<SubmitClaimPage employeeId={employeeId} membershipId={membershipId} onSubmit={submitClaim} onResult={onResult}/>}
      {permitted && page==='history'&&<HistoryPage entries={employeeEntries} storageAvailable={storageAvailable} onClear={clearHistory} onOpen={openEntry}/>}
      {permitted && page==='about'&&<AboutPage/>}
      {permitted && page==='result'&&result&&<ResultPage result={result} claim={submittedClaim} storageWarning={storageWarning} loadAIExplanation={getClaimAIExplanation} onNavigate={navigate} onNew={()=>navigate('submit')}/>}
      {permitted && page==='result'&&!result&&<AccessDenied onBack={()=>navigate('dashboard')}/>}
    </div></main>
  </div>
}
