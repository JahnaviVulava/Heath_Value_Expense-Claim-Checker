import { ShieldCheck } from 'lucide-react'
import { appConfig } from '../config'

export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <div className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-brand-500 text-white shadow-sm">
        <ShieldCheck size={25} strokeWidth={2.2} aria-hidden="true" />
      </div>
      {!compact && <span className="max-w-[155px] text-sm font-bold leading-tight tracking-wide text-white">{appConfig.appName}</span>}
    </div>
  )
}
