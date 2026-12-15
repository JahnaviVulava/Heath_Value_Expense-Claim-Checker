import { Activity, ArrowRight, Check, CircleHelp, FileText, RefreshCw, ShieldAlert } from 'lucide-react'
import { EmptyState } from '../components/EmptyState'
import { PageHeader } from '../components/PageHeader'
import type { LocalClaimRecord, NavigationPage } from '../types'

const metrics = [
  ['Total claims checked', 'all', FileText, 'blue'], ['Approved', 'APPROVE', Check, 'green'],
  ['Rejected', 'REJECT', ShieldAlert, 'red'], ['Needs information', 'NEEDS_INFO', CircleHelp, 'amber'],
] as const

export function DashboardPage({ entries, health, healthLoading, onRefresh, onNavigate, onOpen }: {
  entries: LocalClaimRecord[]; health: 'checking' | 'online' | 'offline'; healthLoading: boolean
  onRefresh: () => void; onNavigate: (page: NavigationPage) => void; onOpen: (entry: LocalClaimRecord) => void
}) {
  return <>
    <PageHeader title="Dashboard" subtitle="A summary of claim checks recorded in this browser" />
    <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">{metrics.map(([label, decision, Icon, tone])=>{
      const count = decision === 'all' ? entries.length : entries.filter(entry=>entry.decision===decision).length
      return <section key={label} className="panel-card flex min-h-28 items-center gap-4 p-5"><span className={`metric-icon metric-${tone}`}><Icon size={21}/></span><div><p className="text-sm font-medium text-slate-500">{label}</p><p className="mt-1 text-2xl font-bold text-slate-900">{count}</p><p className="text-xs text-slate-500">Local browser history</p></div></section>
    })}</div>
    <div className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3"><p className="text-sm text-slate-700" role="status">API status: <strong className={health==='online'?'text-emerald-700':health==='offline'?'text-rose-700':'text-slate-600'}>{health==='online'?'Reachable':health==='offline'?'Unavailable':'Checking'}</strong><span className="ml-1 text-slate-500">(connection only; does not verify database health)</span></p><button type="button" onClick={onRefresh} disabled={healthLoading} className="secondary-button min-h-9 px-3 py-1.5"><RefreshCw size={15} className={healthLoading?'animate-spin':''}/>Check connection</button></div>
    <div className="grid gap-5 xl:grid-cols-[1.1fr_0.9fr]">
      <section className="panel-card p-5 sm:p-6"><div className="mb-5 flex items-start justify-between"><div><h2 className="text-base font-bold text-slate-900">Recent activity</h2><p className="mt-1 text-sm text-slate-500">Most recent locally saved decisions</p></div><Activity size={20} className="text-slate-400"/></div>
        {entries.length===0?<EmptyState icon={Activity} title="No local claim checks yet">A claim appears here after the API returns a decision. Results are stored only in this browser.</EmptyState>:<ul className="divide-y divide-slate-100">{entries.slice(0,5).map(entry=><li key={entry.local_id}><button type="button" onClick={()=>onOpen(entry)} className="flex w-full items-center justify-between gap-3 py-3 text-left hover:bg-slate-50"><span><span className="block font-semibold text-slate-800">{entry.claim_id||'Claim ID unavailable'}</span><span className="text-xs text-slate-500">{entry.category} · ₹{entry.amount.toFixed(2)}</span></span><DecisionPill decision={entry.decision}/></button></li>)}</ul>}
        <button type="button" onClick={()=>onNavigate('history')} className="mt-4 inline-flex items-center gap-1 text-sm font-semibold text-brand-700">View local history <ArrowRight size={16}/></button>
      </section>
      <section className="panel-card flex flex-col p-5 sm:p-6"><div><h2 className="text-base font-bold text-slate-900">Check a claim</h2><p className="mt-1 text-sm text-slate-500">Submit claim information and reviewed bill text to the configured policy service.</p></div><div className="my-auto py-8 text-center"><span className="mx-auto grid h-14 w-14 place-items-center rounded-2xl bg-brand-50 text-brand-700"><FileText size={27}/></span><p className="mt-3 text-sm text-slate-600">The backend evaluates benchmark claims with B0–B8 and operational submissions with B0–B11.</p></div><button type="button" onClick={()=>onNavigate('submit')} className="primary-button w-full">Start a claim <ArrowRight size={16}/></button></section>
    </div>
    <p className="mt-5 text-xs text-slate-500">Counts reflect saved results in this browser only. Backend evaluations are not persisted by the service.</p>
  </>
}

export function DecisionPill({decision}: {decision: LocalClaimRecord['decision']}) { const cls=decision==='APPROVE'?'bg-emerald-50 text-emerald-800':decision==='REJECT'?'bg-rose-50 text-rose-800':'bg-amber-50 text-amber-900'; return <span className={`rounded-full px-2.5 py-1 text-xs font-bold ${cls}`}>{decision==='NEEDS_INFO'?'Needs information':decision}</span> }
