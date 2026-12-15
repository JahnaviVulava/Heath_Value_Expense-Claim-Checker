import { useEffect, useState } from 'react'
import { ArrowLeft, CheckCircle2, CircleHelp, RotateCcw, ShieldX } from 'lucide-react'
import { PageHeader } from '../components/PageHeader'
import type { ClaimAIExplanation, ClaimInput, ClaimResult, NavigationPage } from '../types'

type Props = {
  result: ClaimResult
  claim: ClaimInput | null
  storageWarning?: boolean
  loadAIExplanation?: (claimId: string) => Promise<ClaimAIExplanation>
  onNavigate: (page: NavigationPage) => void
  onNew: () => void
}

export function ResultPage({ result, claim, storageWarning = false, loadAIExplanation, onNavigate, onNew }: Props) {
  const decision = result.decision
  const style = decision === 'APPROVE' ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
    : decision === 'REJECT' ? 'border-rose-200 bg-rose-50 text-rose-900' : 'border-amber-200 bg-amber-50 text-amber-950'
  const Icon = decision === 'APPROVE' ? CheckCircle2 : decision === 'REJECT' ? ShieldX : CircleHelp
  const [ai, setAI] = useState<ClaimAIExplanation | null>(null)
  const [aiLoading, setAILoading] = useState(false)
  const [aiError, setAIError] = useState('')

  useEffect(() => {
    let active = true
    setAI(null); setAIError('')
    if (!result.claim_id || !loadAIExplanation) return () => { active = false }
    setAILoading(true)
    void loadAIExplanation(result.claim_id).then(value => {
      if (active) setAI(value)
    }).catch(() => {
      if (active) setAIError('The optional explanation could not be loaded. The saved deterministic result remains authoritative.')
    }).finally(() => { if (active) setAILoading(false) })
    return () => { active = false }
  }, [result.claim_id, loadAIExplanation])

  return <>
    <PageHeader title="Claim result" subtitle="Decision returned by the configured claim service" />
    {storageWarning && <p role="status" className="mb-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">The service returned this decision, but browser storage could not save it to local history.</p>}
    <section className={`panel-card mb-5 border p-6 text-center sm:p-9 ${style}`}>
      <Icon size={48} className="mx-auto" />
      <h2 className="mt-3 text-2xl font-extrabold">{decision === 'NEEDS_INFO' ? 'NEEDS INFORMATION' : decision}</h2>
      <p className="mx-auto mt-2 max-w-2xl text-sm leading-relaxed">{result.explanation}</p>
      <p className="mt-3 text-xs font-semibold uppercase tracking-wide">Deterministic policy decision (B0–B11)</p>
    </section>

    <section aria-labelledby="ai-explanation-title" className="panel-card mb-5 p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="ai-explanation-title" className="text-base font-bold">AI explanation <span className="ml-1 text-xs font-normal text-slate-500">Advisory only</span></h3>
        <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-700">
          {aiLoading ? 'Loading' : ai?.ai_status ?? (aiError ? 'Unavailable' : 'Not loaded')}
        </span>
      </div>
      <p className="mt-3 text-sm leading-relaxed text-slate-700">
        {aiLoading ? 'Loading the company-scoped explanation…' : aiError || ai?.plain_language_explanation || 'AI explanation is not available yet. The deterministic result above remains authoritative.'}
      </p>
      {ai && <>
        {ai.ai_generated && <p className="mt-2 text-xs font-semibold uppercase tracking-wide text-indigo-700">AI-generated content · does not change the deterministic policy decision</p>}
        {ai.detected_issues.length > 0 && <div className="mt-4"><h4 className="text-sm font-semibold">Confirmed deterministic findings</h4><ul className="mt-2 list-inside list-disc space-y-1 text-sm text-slate-700">{ai.detected_issues.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul></div>}
        {ai.findings.length > 0 && <div className="mt-4"><h4 className="text-sm font-semibold">Policy findings explained</h4><ul className="mt-2 space-y-2 text-sm text-slate-700">{ai.findings.map((item, index) => <li key={`${item.rule_reference}-${index}`}><strong>{item.rule_reference}:</strong> {item.explanation}</li>)}</ul></div>}
        {ai.missing_information.length > 0 && <StringList title="Missing information" items={ai.missing_information} />}
        {ai.corrective_actions.length > 0 && <StringList title="Suggested corrections" items={ai.corrective_actions} />}
        {ai.advisory_observations.length > 0 && <StringList title="Advisory observations" items={ai.advisory_observations} />}
        {ai.sources.length > 0 && <div className="mt-4"><h4 className="text-sm font-semibold">Retrieved company policy sources</h4><ul className="mt-2 space-y-2">{ai.sources.map(source => <li key={source.chunk_id} className="rounded-lg bg-slate-50 px-3 py-2 text-sm text-slate-700"><span className="font-medium">{source.document_name}</span>{source.section_heading && ` · ${source.section_heading}`}{source.page_number && ` · page ${source.page_number}`}<span className="ml-2 text-xs text-slate-500">relevance {source.relevance_score.toFixed(3)}</span></li>)}</ul></div>}
      </>}
    </section>

    <div className="grid gap-5 lg:grid-cols-2">
      <section className="panel-card p-5 sm:p-6"><h3 className="text-base font-bold">Detected issues</h3>{result.detected_issues.length ? <ul className="mt-3 list-inside list-disc space-y-2 text-sm text-slate-700">{result.detected_issues.map((issue, i) => <li key={`${i}-${issue}`}>{issue}</li>)}</ul> : <p className="mt-3 text-sm text-slate-500">No issues were returned.</p>}</section>
      <section className="panel-card p-5 sm:p-6"><h3 className="text-base font-bold">Policy rules applied</h3>{result.policy_rules.length ? <ul className="mt-3 space-y-2">{result.policy_rules.map((rule, i) => <li key={`${i}-${rule}`} className="rounded-lg bg-slate-50 px-3 py-2 text-sm font-medium text-slate-700">{rule}</li>)}</ul> : <p className="mt-3 text-sm text-slate-500">No policy references were returned.</p>}</section>
    </div>
    <details className="panel-card mt-5 p-5"><summary className="cursor-pointer font-semibold">View claim details</summary><dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2">{[['Claim ID', result.claim_id || 'Not returned'], ['Employee ID', claim?.employee_id], ['Amount', claim ? `₹${claim.amount.toFixed(2)}` : undefined], ['Category', claim?.category], ['Bill date', claim?.bill_date]].filter(item => item[1]).map(([label, value]) => <div key={String(label)}><dt className="text-slate-500">{label}</dt><dd className="font-semibold text-slate-800">{value}</dd></div>)}</dl></details>
    <div className="mt-6 flex flex-col-reverse justify-between gap-3 sm:flex-row"><button type="button" className="secondary-button" onClick={() => onNavigate('dashboard')}><ArrowLeft size={16} />Dashboard</button><button type="button" className="primary-button" onClick={onNew}><RotateCcw size={16} />Submit another claim</button></div>
  </>
}

function StringList({ title, items }: { title: string; items: string[] }) {
  return <div className="mt-4"><h4 className="text-sm font-semibold">{title}</h4><ul className="mt-2 list-inside list-disc space-y-1 text-sm text-slate-700">{items.map((item, index) => <li key={`${index}-${item}`}>{item}</li>)}</ul></div>
}
