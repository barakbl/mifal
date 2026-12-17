import { useId } from 'react'
import { AlertTriangleIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import type { KickoffChoice } from './kickoff'

const OPTIONS: { id: KickoffChoice; label: string; sub: (name: string) => string }[] = [
  { id: 'run', label: 'Run now on Development', sub: () => 'Starts a run with the default workflow.' },
  { id: 'design', label: 'Open it in Feature design', sub: (name) => `Adds the design workflow to ${name} first; a new repo only has the default one.` },
  { id: 'backlog', label: 'Leave it in Backlog', sub: () => 'Nothing runs. Pick it up from the board later.' },
]

/** The board step of a kickoff ticket: what happens to the first ticket of a new project (#1023). */
export function KickoffChoices({ name, title, value, onChange, designOffered, error, disabled }: {
  name: string
  title: string
  value: KickoffChoice
  onChange: (c: KickoffChoice) => void
  /** false when the server has no design template: the choice is hidden */
  designOffered: boolean
  error: string | null
  disabled: boolean
}) {
  const group = useId()
  return (
    <div data-testid="kickoff-choices" className="flex flex-col gap-4">
      <div>
        <h2 className="text-base font-semibold">What next for the ticket?</h2>
        <p className="mt-1 text-sm text-muted-foreground">In {name}</p>
      </div>
      {title && <p data-testid="kickoff-ticket" className="rounded-lg border bg-card p-3 text-sm font-medium [overflow-wrap:anywhere]">{title}</p>}
      <fieldset className="flex flex-col gap-2" disabled={disabled}>
        <legend className="sr-only">Choose</legend>
        {OPTIONS.filter((o) => o.id !== 'design' || designOffered).map((o) => (
          <label
            key={o.id}
            className={cn('flex cursor-pointer items-start gap-3 rounded-lg border p-3 has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/40 max-md:min-h-11', value === o.id && 'border-brand bg-brand/5')}
          >
            <input
              type="radio"
              name={group}
              value={o.id}
              checked={value === o.id}
              onChange={() => onChange(o.id)}
              data-testid={`kickoff-choice-${o.id}`}
              className="mt-0.5 size-4 shrink-0 accent-[var(--brand)]"
            />
            <span className="min-w-0 text-sm">
              <span className="font-medium">{o.label}</span>
              <span className="mt-0.5 block text-xs leading-relaxed text-muted-foreground">{o.sub(name)}</span>
            </span>
          </label>
        ))}
      </fieldset>
      {error && (
        <p role="alert" data-testid="kickoff-error" className="flex items-start gap-2 rounded-lg border border-status-warn/40 bg-status-warn/10 p-3 text-sm">
          <AlertTriangleIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-status-warn-text" />
          <span>{error}</span>
        </p>
      )}
    </div>
  )
}
