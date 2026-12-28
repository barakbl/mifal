import { CheckCircle2Icon, XCircleIcon } from 'lucide-react'
import type { ProgramResult } from '@/lib/api/types'
import { cn } from '@/lib/utils'

/** The same tests run against each program of the repo (for example a rewrite in another language); one line each. */
export function ProgramResults({ programs, measuredOn }: { programs: ProgramResult[]; measuredOn: string }) {
  if (programs.length === 0) return null
  return (
    <section aria-labelledby="programs-title" className="rounded-2xl border bg-card p-4 sm:p-5" data-testid="program-results">
      <h2 id="programs-title" className="text-sm font-semibold">The same tests, each program</h2>
      <ul className="mt-3 grid gap-2">
        {programs.map((p) => {
          const ok = p.failed === 0 && !p.reason
          return (
            <li key={p.name} data-testid={`program-${p.name}`} data-ok={ok} className={cn('flex items-start gap-3 rounded-xl border p-3', ok ? 'border-status-ok/30 bg-status-ok/5' : 'border-status-fail/30 bg-status-fail/5')}>
              {ok ? <CheckCircle2Icon className="mt-0.5 size-4 shrink-0 text-status-ok-text" aria-hidden /> : <XCircleIcon className="mt-0.5 size-4 shrink-0 text-status-fail-text" aria-hidden />}
              <div className="min-w-0">
                <p className="text-sm font-medium">{p.name}{p.name === measuredOn && <span className="ml-2 text-xs font-normal text-muted-foreground">measured here</span>}</p>
                <p className="text-sm text-muted-foreground">{ok ? `All ${p.passed} test${p.passed === 1 ? '' : 's'} pass.` : `${p.passed} pass, ${p.failed} fail.`}</p>
                {!ok && p.reason && <p className="mt-1 break-words text-xs text-muted-foreground" data-testid={`program-${p.name}-reason`}>{p.reason}</p>}
              </div>
            </li>
          )
        })}
      </ul>
      {measuredOn && <p className="mt-3 text-xs text-muted-foreground">The code the tests run and the mistakes they catch were measured on {measuredOn}.</p>}
    </section>
  )
}
