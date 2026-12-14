import { useState } from 'react'
import { ClipboardList, Trash2 } from 'lucide-react'
import { EmptyState } from '../components/EmptyState'
import { PageHeader } from '../components/PageHeader'
import { DecisionPill } from './DashboardPage'
import type { LocalClaimRecord } from '../types'

export function HistoryPage({entries, storageAvailable, onClear, onOpen}: {entries:LocalClaimRecord[];storageAvailable:boolean;onClear:()=>boolean;onOpen:(entry:LocalClaimRecord)=>void}) {
  const [message,setMessage]=useState('')
  const clear=()=>{if(onClear()){setMessage('Local history cleared.')}else{setMessage('Browser storage is unavailable; history could not be cleared.')}}
  return <><PageHeader title="Claim history" subtitle="Results saved in this browser"/><div className="mb-5 rounded-xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-900">This history is stored locally in the current browser. It is not saved by the backend or synchronized with other browsers or users.</div>
    <section className="panel-card p-5 sm:p-7">{!storageAvailable&&<p role="alert" className="mb-4 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Browser storage is currently unavailable. Results may not persist.</p>}
      {entries.length===0?<EmptyState icon={ClipboardList} title="No saved claim checks">After the service returns a decision, it will be listed here if browser storage is available.</EmptyState>:<><div className="mb-4 flex justify-end"><button type="button" onClick={clear} className="secondary-button text-rose-700"><Trash2 size={16}/>Clear local history</button></div><div className="overflow-x-auto"><table className="w-full min-w-[650px] text-left text-sm"><thead><tr className="border-b border-slate-200 text-xs uppercase tracking-wide text-slate-500"><th className="p-3">Claim ID</th><th className="p-3">Decision</th><th className="p-3">Amount</th><th className="p-3">Category</th><th className="p-3">Checked</th><th className="p-3"><span className="sr-only">Details</span></th></tr></thead><tbody>{entries.map(entry=><tr key={entry.local_id} className="border-b border-slate-100"><td className="p-3 font-semibold">{entry.claim_id||'Unavailable'}</td><td className="p-3"><DecisionPill decision={entry.decision}/></td><td className="p-3">₹{entry.amount.toFixed(2)}</td><td className="p-3">{entry.category}</td><td className="p-3">{new Date(entry.submitted_at).toLocaleString()}</td><td className="p-3"><button type="button" onClick={()=>onOpen(entry)} className="font-semibold text-brand-700">View</button></td></tr>)}</tbody></table></div></>}
      {message&&<p role="status" className="mt-4 text-sm text-slate-600">{message}</p>}
    </section></>
}
