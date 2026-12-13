import { useState } from 'react'
import { api } from '@/lib/api/client'
import type { PhoneRouteShots, PhoneShots } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { SectionLabel } from './common'
import { usePhoneShots } from './hooks'

const SIZES = ['360', '390'] as const
const THEMES = ['light', 'dark'] as const

/** UI and UX reviewers (agent-ui.md, agent-ux.md) are the steps whose brief has the phone shots. */
export function isPhoneReviewer(step: { role?: string | null; agent?: string | null }): boolean {
  const name = (step.agent ?? '').split('/').pop() ?? ''
  return step.role === 'reviewer' && (name === 'agent-ui.md' || name === 'agent-ux.md')
}

function Toggle<T extends string>({ label, value, options, onChange, testId }: { label: string; value: T; options: readonly T[]; onChange: (v: T) => void; testId: string }) {
  return (
    <div role="group" aria-label={label} className="flex gap-1" data-testid={testId}>
      {options.map((o) => (
        <button
          key={o} type="button" aria-pressed={value === o} onClick={() => onChange(o)}
          className={cn('min-h-11 min-w-11 rounded-lg border px-3 text-xs font-medium', value === o ? 'border-primary bg-primary/10 text-foreground' : 'text-muted-foreground')}
        >
          {o === 'light' || o === 'dark' ? o : `${o} px`}
        </button>
      ))}
    </div>
  )
}

function Shot({ side, path, ticket, seq, alt }: { side: string; path: string | null; ticket: string; seq: number; alt: string }) {
  const repo = useRepoId()
  return (
    <figure className="min-w-0 space-y-1">
      <figcaption className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">{side}</figcaption>
      {path ? (
        <a href={api.phoneShotUrl(repo, ticket, seq, path)} target="_blank" rel="noreferrer" aria-label={`Open ${alt} full size`} className="block min-h-11">
          <img src={api.phoneShotUrl(repo, ticket, seq, path)} alt={alt} loading="lazy" className="max-h-[32rem] w-full max-w-[360px] rounded-lg border object-top object-cover" />
        </a>
      ) : <p className="rounded-lg border border-dashed px-3 py-6 text-center text-xs text-muted-foreground">No {side} shot</p>}
    </figure>
  )
}

function RouteShots({ route, size, theme, ticket, seq }: { route: PhoneRouteShots; size: string; theme: string; ticket: string; seq: number }) {
  const pair = route.shots.find((s) => s.size === size && s.theme === theme)
  return (
    <section className="space-y-1.5" data-testid="phone-route">
      <h4 className="break-all font-mono text-xs font-semibold">{route.pattern}</h4>
      {pair ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Shot side="before" path={pair.before} ticket={ticket} seq={seq} alt={`${route.pattern} before, ${size} px, ${theme}`} />
          <Shot side="after" path={pair.after} ticket={ticket} seq={seq} alt={`${route.pattern} after, ${size} px, ${theme}`} />
        </div>
      ) : <p className="text-xs text-muted-foreground">No shots at {size} px, {theme}.</p>}
    </section>
  )
}

export function PhoneShotsView({ data, ticket, seq }: { data: PhoneShots; ticket: string; seq: number }) {
  const [size, setSize] = useState<string>('360')
  const [theme, setTheme] = useState<string>('light')
  if (data.routes.length === 0 && data.skipped.length === 0) return null
  return (
    <div className="space-y-3 rounded-lg border bg-card px-3 py-2.5" data-testid="phone-shots">
      <SectionLabel>Phone shots</SectionLabel>
      <p className="text-xs text-muted-foreground">
        The pages this change touches, before it (the run's base) and after it, as the UI and UX reviewers saw them.
      </p>
      <div className="flex flex-wrap gap-3">
        <Toggle label="Width" value={size} options={SIZES} onChange={setSize} testId="phone-size" />
        <Toggle label="Theme" value={theme} options={THEMES} onChange={setTheme} testId="phone-theme" />
      </div>
      {data.routes.map((r) => <RouteShots key={r.pattern} route={r} size={size} theme={theme} ticket={ticket} seq={seq} />)}
      {data.violations.length > 0 && (
        <div>
          <p className="text-xs font-medium">The audit's violations after the change</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-muted-foreground">
            {data.violations.slice(0, 10).map((v) => <li key={v} className="break-words">{v}</li>)}
          </ul>
        </div>
      )}
      {data.skipped.length > 0 && (
        <p className="break-words text-xs text-muted-foreground" data-testid="phone-skipped">
          Not shot: {data.skipped.map((s) => `${s.pattern} (${s.reason})`).join(', ')}
        </p>
      )}
    </div>
  )
}

export function PhoneShotsPanel({ ticket, seq }: { ticket: string; seq: number }) {
  const q = usePhoneShots(ticket, seq)
  return q.data ? <PhoneShotsView data={q.data} ticket={ticket} seq={seq} /> : null
}
