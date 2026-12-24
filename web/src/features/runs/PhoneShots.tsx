import { useState } from 'react'
import { api } from '@/lib/api/client'
import type { PhoneRouteShots, PhoneShots } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { SectionLabel } from './common'
import { usePhoneShots } from './hooks'

/** The sizes of a run's shots: keep in step with `phone_audit.SHOT_SIZES`. `iphone-open` is the Duo open, between phone and desktop. */
const SIZES = ['360', '390', 'iphone-open'] as const
const SIZE_LABEL: Record<string, string> = { '360': '360 px', '390': '390 px', 'iphone-open': 'Open 951 px' }
const sizeLabel = (size: string) => SIZE_LABEL[size] ?? `${size} px`
const THEMES = ['light', 'dark'] as const

/** The reviewers whose brief has the phone shots; keep in step with `phone_audit.UI_REVIEWERS` on the server. */
const PHONE_REVIEWERS = ['agent-ui.md', 'agent-ux.md', 'agent-ui-ux.md']

/** UI, UX and combined UI and UX reviewers are the steps whose brief has the phone shots. */
export function isPhoneReviewer(step: { role?: string | null; agent?: string | null }): boolean {
  const name = (step.agent ?? '').split('/').pop() ?? ''
  return step.role === 'reviewer' && PHONE_REVIEWERS.includes(name)
}

function Toggle<T extends string>({ label, value, options, onChange, testId }: { label: string; value: T; options: readonly T[]; onChange: (v: T) => void; testId: string }) {
  return (
    <div role="group" aria-label={label} className="flex gap-1" data-testid={testId}>
      {options.map((o) => (
        <button
          key={o} type="button" aria-pressed={value === o} onClick={() => onChange(o)}
          className={cn('min-h-11 min-w-11 rounded-lg border px-3 text-xs font-medium', value === o ? 'border-primary bg-primary/10 text-foreground' : 'text-muted-foreground')}
        >
          {o === 'light' || o === 'dark' ? o : sizeLabel(o)}
        </button>
      ))}
    </div>
  )
}

function Shot({ side, path, ticket, seq, alt }: { side: string; path: string | null; ticket: string; seq: number; alt: string }) {
  const repo = useRepoId()
  const [failed, setFailed] = useState(false)
  return (
    <figure className="min-w-0 space-y-1">
      <figcaption className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">{side}</figcaption>
      {path && !failed ? (
        <>
        <a href={api.phoneShotUrl(repo, ticket, seq, path)} target="_blank" rel="noreferrer" aria-label={`Open ${alt} full size`} className="block min-h-11">
          <img src={api.phoneShotUrl(repo, ticket, seq, path)} alt={alt} loading="lazy" className="max-h-[32rem] w-full max-w-[360px] rounded-lg border object-top object-cover" onError={() => setFailed(true)} />
        </a>
        <p className="text-[11px] text-muted-foreground">Tap to open full size</p>
        </>
      ) : <p className="rounded-lg border border-dashed px-3 py-6 text-center text-xs text-muted-foreground">{path ? `The ${side} shot could not be loaded` : `No ${side} shot`}</p>}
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
          <Shot key={pair.before ?? "none"} side="before" path={pair.before} ticket={ticket} seq={seq} alt={`${route.pattern} before, ${sizeLabel(size)}, ${theme}`} />
          <Shot key={pair.after ?? "none"} side="after" path={pair.after} ticket={ticket} seq={seq} alt={`${route.pattern} after, ${sizeLabel(size)}, ${theme}`} />
        </div>
      ) : <p className="text-xs text-muted-foreground">No shots at {sizeLabel(size)}, {theme}.</p>}
    </section>
  )
}

/** The engine's skip strings ("before: time limit", "audit error: X") in plain words; unknown ones pass through. */
export function skipReason(reason: string): string {
  const m = /^(before|after|audit)?:?\s*(.*)$/i.exec(reason.trim())
  const side = m?.[1]?.toLowerCase()
  const rest = (m?.[2] ?? reason).trim()
  const when = side === 'before' || side === 'after' ? ` for the ${side} shot` : ''
  if (/^time limit$/i.test(rest)) return `ran out of time${when}`
  const err = /^audit error:?\s*(.*)$/i.exec(reason.trim())
  if (err) return `the audit failed${err[1] ? ` (${err[1]})` : ''}`
  return reason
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
          {data.violations.length > 10 && <p data-testid="phone-violations-more" className="mt-1 text-xs text-muted-foreground">...and {data.violations.length - 10} more</p>}
        </div>
      )}
      {data.skipped.length > 0 && (
        <div className="text-xs text-muted-foreground" data-testid="phone-skipped">
          <p>Not shot:</p>
          <ul className="mt-0.5 list-disc space-y-0.5 pl-4">
            {data.skipped.map((s) => <li key={s.pattern} className="break-words"><span className="font-mono">{s.pattern}</span>: {skipReason(s.reason)}</li>)}
          </ul>
        </div>
      )}
    </div>
  )
}

export function PhoneShotsPanel({ ticket, seq }: { ticket: string; seq: number }) {
  const q = usePhoneShots(ticket, seq)
  if (q.isPending) return <div data-testid="phone-shots-loading" aria-busy="true" className="h-24 rounded-lg border bg-muted/40 motion-safe:animate-pulse" />
  if (q.isError) return <p data-testid="phone-shots-error" className="text-xs text-muted-foreground">Phone shots could not be loaded.</p>
  return q.data ? <PhoneShotsView data={q.data} ticket={ticket} seq={seq} /> : null
}
