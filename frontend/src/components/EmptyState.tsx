import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

export function EmptyState({ icon: Icon, title, children }: { icon: LucideIcon; title: string; children: ReactNode }) {
  return (
    <div className="flex min-h-64 flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-slate-50/70 px-6 py-10 text-center">
      <span className="grid h-12 w-12 place-items-center rounded-2xl bg-brand-50 text-brand-600"><Icon size={23} strokeWidth={1.8} /></span>
      <h3 className="mt-4 text-base font-semibold text-slate-900">{title}</h3>
      <div className="mt-2 max-w-lg text-sm leading-relaxed text-slate-500">{children}</div>
    </div>
  )
}
