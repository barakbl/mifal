import type { CSSProperties, ReactNode } from 'react'
import { cn } from '@/lib/utils'

export type { CSSProperties }

/** One white card of the idea page: a heading with a small grey remark, an optional action at the right, then the body. */
export function Card({ testId, id, title, sub, action, className, children }: { testId: string; id: string; title: string; sub?: ReactNode; action?: ReactNode; className?: string; children: ReactNode }) {
  return (
    <section data-testid={testId} aria-labelledby={id} className={cn('rounded-xl border bg-card p-4 text-card-foreground shadow-xs', className)}>
      <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1">
        <h2 id={id} className="text-base font-semibold">{title}</h2>
        {sub && <span className="text-sm text-muted-foreground">{sub}</span>}
        {action && <span className="ml-auto flex items-center gap-1">{action}</span>}
      </div>
      {children}
    </section>
  )
}
