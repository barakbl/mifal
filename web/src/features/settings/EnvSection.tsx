import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { KeyRoundIcon, RotateCwIcon, TriangleAlertIcon } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Switch } from '@/components/ui/switch'
import { api, qk } from '@/lib/api/client'
import type { EnvCandidate } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { envFromForm, envToForm, MAX_ENV_ALLOW, type FormErrors, type FormValues } from './forms'
import { SectionCard } from './layout'

function Pill({ children, tone }: { children: React.ReactNode; tone: 'ok' | 'info' | 'brand' }) {
  return (
    <span
      className={cn(
        'inline-flex h-5 items-center rounded-full px-2 text-[11px] font-medium ring-1 ring-inset',
        tone === 'ok' && 'bg-status-ok/10 text-status-ok-text ring-status-ok/25',
        tone === 'info' && 'bg-muted text-muted-foreground ring-border',
        tone === 'brand' && 'bg-brand/10 text-brand ring-brand/25',
      )}
    >
      {children}
    </span>
  )
}

function CandidateRow({ c, checked, onToggle }: { c: EnvCandidate; checked: boolean; onToggle: (on: boolean) => void }) {
  const labelId = `env-${c.name}-label`
  const descId = `env-${c.name}-desc`
  return (
    <li data-testid={`env-row-${c.name}`} className="flex items-start gap-3 px-4 py-3 sm:px-5">
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span id={labelId} className="break-all font-mono text-[13px] font-medium">{c.name}</span>
          {c.in_dotenv && <Pill tone="ok">In .env</Pill>}
          {c.in_environ && <Pill tone="info">In environment</Pill>}
          {c.suggested && <Pill tone="brand">Suggested</Pill>}
          {c.secret && <Pill tone="info">Secret</Pill>}
        </div>
        {c.purpose && <p id={descId} className="mt-0.5 text-xs leading-relaxed text-muted-foreground">{c.purpose}</p>}
        {!c.in_dotenv && !c.in_environ && (
          <p className="mt-0.5 text-xs text-muted-foreground">Not set on this machine yet, so nothing is passed until it is.</p>
        )}
      </div>
      <Switch
        data-testid={`env-toggle-${c.name}`}
        aria-labelledby={labelId}
        aria-describedby={c.purpose ? descId : undefined}
        checked={checked}
        onCheckedChange={onToggle}
        className="mt-0.5 shrink-0"
      />
    </li>
  )
}

/** "Environment for agents and checks": which env var names (from .env or the environment) are passed to agents and checks. */
export function EnvSection({ repo, values, set, errors }: {
  repo: string
  values: FormValues
  set: (k: string, v: string) => void
  errors: FormErrors
}) {
  const q = useQuery({ queryKey: qk.envCandidates(repo), queryFn: () => api.listEnvCandidates(repo) })
  const allowed = useMemo(() => new Set(envFromForm(values.env_allow)), [values.env_allow])
  const candidates = useMemo(() => q.data ?? [], [q.data])
  // names already allowed but unknown to the server's list stay visible, so saving never drops them silently
  const extras = useMemo(() => [...allowed].filter((n) => !candidates.some((c) => c.name === n)), [allowed, candidates])
  const rows: EnvCandidate[] = [
    ...candidates,
    ...extras.map((name) => ({ name, in_dotenv: false, in_environ: false, allowed: true, suggested: false, purpose: '', secret: false })),
  ]
  const toggle = (name: string, on: boolean) => {
    const next = new Set(allowed)
    if (on) next.add(name)
    else next.delete(name)
    // keep the list's order stable: candidates first, then the rest
    const order = rows.map((r) => r.name)
    set('env_allow', envToForm([...next].sort((a, b) => order.indexOf(a) - order.indexOf(b))))
  }
  const err = errors.env_allow
  return (
    <SectionCard
      id="env"
      title="Environment for agents and checks"
      description="Variables from this repo’s .env or your environment that mifal passes to agents, checks and setup. The default is none."
    >
      <div data-testid="env-warning" className="flex items-start gap-2.5 bg-status-warn/8 px-4 py-3 text-sm sm:px-5">
        <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-status-warn-text" aria-hidden />
        <p className="text-muted-foreground">
          <strong className="font-medium text-foreground">Values are passed to agents</strong> and redacted from logs and the UI. Only allow what a run needs: an agent can read any variable it receives.
        </p>
      </div>
      {q.isPending ? (
        <div className="space-y-3 p-4" aria-busy="true" aria-label="Loading environment variables">
          {[0, 1, 2].map((i) => <Skeleton key={i} className="h-10" />)}
        </div>
      ) : q.isError ? (
        <div role="alert" data-testid="env-error" className="flex flex-wrap items-center gap-3 px-4 py-4 text-sm sm:px-5">
          <p className="min-w-0 flex-1 text-destructive">Couldn’t load the variables: {(q.error as Error).message}</p>
          <Button type="button" variant="outline" size="sm" className="max-md:h-11" onClick={() => void q.refetch()} disabled={q.isFetching}>
            <RotateCwIcon className={cn(q.isFetching && 'animate-spin')} /> Retry
          </Button>
        </div>
      ) : rows.length === 0 ? (
        <div data-testid="env-empty" className="flex items-start gap-3 px-4 py-5 text-sm text-muted-foreground sm:px-5">
          <KeyRoundIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
          <p>No variables found. Add them to the <code className="font-mono text-[13px] text-foreground">.env</code> in the repo’s main checkout, or let the explorer suggest some.</p>
        </div>
      ) : (
        <ul aria-label="Environment variables" className="divide-y">
          {rows.map((c) => <CandidateRow key={c.name} c={c} checked={allowed.has(c.name)} onToggle={(on) => toggle(c.name, on)} />)}
        </ul>
      )}
      <div className="flex flex-wrap items-center gap-2 px-4 py-2.5 text-xs text-muted-foreground sm:px-5">
        <Badge variant="outline" className="tabular-nums">{allowed.size} of {MAX_ENV_ALLOW}</Badge>
        <span>allowed</span>
        {err && <span role="alert" className="text-destructive">{err}</span>}
      </div>
    </SectionCard>
  )
}
