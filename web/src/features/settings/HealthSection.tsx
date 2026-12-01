import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { CheckIcon, CircleCheckIcon, CircleXIcon, CopyIcon, RotateCwIcon, TriangleAlertIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import type { DoctorCheck } from '@/lib/api/types'
import { useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

const STATUS = {
  ok: { icon: CircleCheckIcon, cls: 'text-status-ok-text', label: 'OK' },
  warn: { icon: TriangleAlertIcon, cls: 'text-status-warn-text', label: 'Warning' },
  error: { icon: CircleXIcon, cls: 'text-status-fail-text', label: 'Error' },
} as const

export function CopyCommand({ command }: { command: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(command)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
    } catch {
      toast.error('Could not copy to the clipboard')
    }
  }
  return (
    <div className="mt-2 flex items-stretch overflow-hidden rounded-lg border bg-muted/50">
      <code data-testid="doctor-fix" className="min-w-0 flex-1 overflow-x-auto px-3 py-2 font-mono text-xs leading-relaxed whitespace-pre">{command}</code>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        aria-label="Copy command"
        onClick={copy}
        className="h-auto w-10 shrink-0 rounded-none border-l text-muted-foreground max-md:w-11"
      >
        {copied ? <CheckIcon className="text-status-ok-text" /> : <CopyIcon />}
      </Button>
    </div>
  )
}

function CheckRow({ check }: { check: DoctorCheck }) {
  const s = STATUS[check.status]
  const Icon = s.icon
  return (
    <li data-testid="doctor-row" data-status={check.status} data-check={check.id} className="flex items-start gap-3 px-4 py-3.5 sm:px-5">
      <Icon aria-label={s.label} role="img" className={cn('mt-0.5 size-5 shrink-0', s.cls)} />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium">{check.label}</p>
        {check.detail && <p className="mt-0.5 text-xs leading-relaxed break-words text-muted-foreground">{check.detail}</p>}
        {check.fix && check.status !== 'ok' && <CopyCommand command={check.fix} />}
      </div>
    </li>
  )
}

/**
 * Doctor checks. `repo` picks the scope: a repo id = machine + that repo's checks; `null` = machine checks only
 * (global settings); omitted = the repo in the URL if any, else machine checks.
 */
export function HealthSection({ repo: repoProp }: { repo?: string | null } = {}) {
  const urlRepo = useOptionalRepoId()
  const repo = repoProp === undefined ? urlRepo : repoProp
  const q = useQuery({
    queryKey: repo ? qk.doctor(repo) : qk.machineDoctor,
    queryFn: () => (repo ? api.getDoctor(repo) : api.getMachineDoctor()),
    staleTime: 30_000,
  })
  const checks = q.data?.checks ?? []
  const problems = checks.filter((c) => c.status !== 'ok').length
  const worstError = checks.some((c) => c.status === 'error')

  return (
    <section id="health" aria-labelledby="health-title" className="scroll-mt-24">
      <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-2">
        <div className="min-w-0 flex-1">
          <h2 id="health-title" className="text-base font-semibold tracking-tight">Health</h2>
          <p className="mt-0.5 text-sm text-muted-foreground">What mifal needs in order to run issues on this machine.</p>
        </div>
        {q.data && (
          <span
            data-testid="doctor-summary"
            className={cn(
              'inline-flex h-6 items-center gap-1.5 rounded-full px-2.5 text-xs font-medium ring-1 ring-inset',
              problems === 0
                ? 'bg-status-ok/12 text-status-ok-text ring-status-ok/25'
                : worstError
                  ? 'bg-status-fail/12 text-status-fail-text ring-status-fail/25'
                  : 'bg-status-warn/12 text-status-warn-text ring-status-warn/25',
            )}
          >
            {problems === 0 ? <CircleCheckIcon className="size-3.5" aria-hidden /> : <TriangleAlertIcon className="size-3.5" aria-hidden />}
            {problems === 0 ? 'All good' : `${problems} ${problems === 1 ? 'issue' : 'issues'}`}
          </span>
        )}
        <Button
          type="button"
          variant="outline"
          data-testid="doctor-recheck"
          className="h-9 max-md:h-11"
          disabled={q.isFetching}
          onClick={() => void q.refetch()}
        >
          <RotateCwIcon className={cn(q.isFetching && 'animate-spin')} /> Re-check
        </Button>
      </div>

      <div className="overflow-hidden rounded-xl border bg-card shadow-[var(--shadow-card)]" aria-busy={q.isFetching}>
        {q.isPending ? (
          <ul className="divide-y" aria-label="Loading health checks">
            {Array.from({ length: 5 }, (_, i) => (
              <li key={i} className="flex items-start gap-3 px-4 py-3.5 sm:px-5">
                <Skeleton className="mt-0.5 size-5 rounded-full" />
                <div className="flex-1 space-y-2"><Skeleton className="h-4 w-1/3" /><Skeleton className="h-3.5 w-3/4" /></div>
              </li>
            ))}
          </ul>
        ) : q.isError ? (
          <div role="alert" className="flex items-start gap-3 px-4 py-4 sm:px-5">
            <CircleXIcon className="mt-0.5 size-5 shrink-0 text-status-fail-text" aria-hidden />
            <div className="text-sm">
              <p className="font-medium">Couldn’t run the health check</p>
              <p className="mt-0.5 text-xs text-muted-foreground">{(q.error as Error).message}</p>
            </div>
          </div>
        ) : (
          <ul className="divide-y" aria-label="Health checks">
            {checks.map((c) => <CheckRow key={c.id} check={c} />)}
          </ul>
        )}
      </div>
    </section>
  )
}
