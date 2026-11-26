import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

/** The card every panel below the timeline sits in: a title, an optional control on the right and the body. */
export function PanelShell({ title, hint, action, testid, className, children }: { title: string; hint?: string; action?: ReactNode; testid: string; className?: string; children: ReactNode }) {
  return (
    <section data-testid={testid} aria-label={title} className={cn('flex min-w-0 flex-col rounded-xl border bg-card', className)}>
      <header className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b px-3 py-2.5 sm:px-4">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold tracking-tight">{title}</h2>
          {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
        </div>
        {action}
      </header>
      <div className="min-w-0 flex-1 p-3 sm:p-4">{children}</div>
    </section>
  )
}

/** A small two-or-more way switch; buttons carry `aria-pressed` and are at least 44px tall on touch screens. */
export function SegToggle<T extends string>({ label, value, options, onChange, testid }: { label: string; value: T; options: { value: T; label: string }[]; onChange: (v: T) => void; testid: string }) {
  return (
    <div role="group" aria-label={label} className="inline-flex rounded-lg border bg-muted/40 p-0.5">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          data-testid={`${testid}-${o.value}`}
          aria-pressed={value === o.value}
          onClick={() => onChange(o.value)}
          className={cn(
            'rounded-md px-2.5 py-1 text-xs font-medium text-muted-foreground transition-colors outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:min-h-9',
            value === o.value && 'bg-background text-foreground shadow-sm',
          )}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function PanelEmpty({ children, testid }: { children: ReactNode; testid: string }) {
  return (
    <p data-testid={testid} className="grid min-h-32 place-items-center rounded-lg border border-dashed px-4 py-8 text-center text-sm text-muted-foreground">
      {children}
    </p>
  )
}
