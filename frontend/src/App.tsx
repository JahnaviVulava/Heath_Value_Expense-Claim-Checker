import { useCallback, useEffect, useState } from 'react'
import { AboutPage } from './pages/AboutPage'
import { DashboardPage } from './pages/DashboardPage'
import { HistoryPage } from './pages/HistoryPage'
import { SubmitClaimPage } from './pages/SubmitClaimPage'
import { ResultPage } from './pages/ResultPage'
import { Sidebar } from './components/Sidebar'
import { getApiHealth } from './api/client.mjs'
import { appConfig } from './config'
import { clearClaimHistory, loadClaimHistory, saveClaimResult } from './storage/claimHistory.mjs'
import type { ClaimInput, ClaimResult, LocalClaimRecord, NavigationPage, Page } from './types'

export default function App() {
  const [page, setPage] = useState<Page>('dashboard')
  const [entries, setEntries] = useState<LocalClaimRecord[]>([])
  const [storageAvailable, setStorageAvailable] = useState(true)
  const [health, setHealth] = useState<'checking'|'online'|'offline'>('checking')
  const [healthLoading, setHealthLoading] = useState(false)
  const [result, setResult] = useState<ClaimResult|null>(null)
  const [submittedClaim, setSubmittedClaim] = useState<ClaimInput|null>(null)
  const [storageWarning, setStorageWarning] = useState(false)

  const refreshHistory = useCallback(() => {
    const loaded = loadClaimHistory()
    setEntries(loaded.entries); setStorageAvailable(loaded.available)
  }, [])
  const checkHealth = useCallback(async () => {
    setHealthLoading(true)
    try { await getApiHealth({baseUrl:appConfig.apiBaseUrl}); setHealth('online') }
    catch { setHealth('offline') }
    finally { setHealthLoading(false) }
  }, [])
  useEffect(()=>{ refreshHistory(); void checkHealth() },[refreshHistory,checkHealth])
  useEffect(()=>{ const id=window.setInterval(()=>void checkHealth(),60000); return ()=>window.clearInterval(id) },[checkHealth])

  const onResult = (next:ClaimResult, claim:ClaimInput) => {
    setResult(next); setSubmittedClaim(claim)
    const saved=saveClaimResult(next,claim)
    setStorageWarning(!saved.saved)
    if (!saved.saved) setStorageAvailable(false)
    refreshHistory(); setPage('result')
  }
  const openEntry = (entry:LocalClaimRecord) => { setResult(entry); setSubmittedClaim(null); setPage('result') }
  const clearHistory = () => { const ok=clearClaimHistory(); if(ok)refreshHistory(); return ok }
  const navigate = (next:NavigationPage) => { setPage(next) }

  return <div className="min-h-screen bg-slate-100 md:flex">
    <Sidebar page={page} onNavigate={navigate} health={health}/>
    <main className="min-w-0 flex-1 px-4 pb-8 pt-5 sm:px-7 sm:pt-7 lg:px-10 lg:pt-9"><div className="mx-auto max-w-[1440px]">
      {page==='dashboard'&&<DashboardPage entries={entries} health={health} healthLoading={healthLoading} onRefresh={()=>void checkHealth()} onNavigate={navigate} onOpen={openEntry}/>}
      {page==='submit'&&<SubmitClaimPage onResult={onResult}/>}
      {page==='history'&&<HistoryPage entries={entries} storageAvailable={storageAvailable} onClear={clearHistory} onOpen={openEntry}/>}
      {page==='about'&&<AboutPage/>}
      {page==='result'&&result&&<ResultPage result={result} claim={submittedClaim} storageWarning={storageWarning} onNavigate={navigate} onNew={()=>{setResult(null);setSubmittedClaim(null);setPage('submit')}}/>}
    </div></main>
  </div>
}
