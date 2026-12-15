import { ShieldAlert } from 'lucide-react'
import { PageHeader } from './PageHeader'

export function AccessDenied({ onBack }: { onBack: () => void }) {
  return <><PageHeader title="Access denied" subtitle="Your account does not have permission to open this page."/><section className="panel-card flex max-w-2xl items-start gap-4 p-6"><ShieldAlert className="shrink-0 text-amber-600"/><div><h2 className="font-bold text-slate-900">This area is not available for your role</h2><p className="mt-1 text-sm text-slate-600">Access is enforced by the server too. If you believe this is incorrect, contact your company administrator.</p><button className="primary-button mt-4" onClick={onBack}>Return to dashboard</button></div></section></>
}
