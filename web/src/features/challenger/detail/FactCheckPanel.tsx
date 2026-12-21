import { CheckCircle2Icon, CircleAlertIcon, FlaskConicalIcon, TimerOffIcon, TriangleAlertIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import type { FactCheckDetail } from '@/lib/api/types'
import { Banner } from '../Banners'
import { dayLabel } from '../lib'

const TITLE: Record<string, { text: string; icon: ReactNode }> = {
  holds: { text: 'The fact check holds', icon: <CheckCircle2Icon className="size-4 text-emerald-600" aria-hidden /> },
  flipped: { text: 'The fact check flipped: the claim no longer holds', icon: <CircleAlertIcon className="size-4 text-amber-600" aria-hidden /> },
  error: { text: 'The fact check could not run', icon: <TriangleAlertIcon className="size-4 text-destructive" aria-hidden /> },
  timeout: { text: 'The fact check timed out', icon: <TimerOffIcon className="size-4 text-destructive" aria-hidden /> },
}

const expected = (c: FactCheckDetail) => [`exit ${c.expect_exit}`, c.expect_contains && `output contains "${c.expect_contains}"`].filter(Boolean).join(', ')

/** The fact check of a card: its state, the command, what it expects and what it saw. A failed run says why and offers Run again. */
export function FactCheckPanel({ check, running, runError, onRun, linkedText }: {
  check: FactCheckDetail | null
  running: boolean
  runError: string | null
  onRun: () => void
  /** a description kept on an older card, when there is no check to load */
  linkedText?: string
}) {
  if (!check) {
    return linkedText ? (
      <section aria-labelledby="fc-h" className="grid gap-2 rounded-xl border bg-card p-4" data-testid="fact-check">
        <h2 id="fc-h" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">Fact check</h2>
        <code className="rounded bg-muted px-2 py-1.5 font-mono text-xs break-all">{linkedText}</code>
      </section>
    ) : null
  }
  const state = running ? 'running' : check.last_result ?? 'none'
  const title = running
    ? { text: 'The fact check is running', icon: <FlaskConicalIcon className="size-4 animate-pulse text-primary" aria-hidden /> }
    : TITLE[state] ?? { text: 'The fact check has not run yet', icon: <FlaskConicalIcon className="size-4 text-muted-foreground" aria-hidden /> }
  const failed = !running && (state === 'error' || state === 'timeout')
  return (
    <section aria-labelledby="fc-h" className="grid gap-3 rounded-xl border bg-card p-4" data-testid="fact-check" data-state={state}>
      <h2 id="fc-h" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">Fact check</h2>
      <p className="flex items-center gap-2 text-sm font-semibold" data-testid="fact-check-title">{title.icon}{title.text}</p>
      {failed && (
        <Banner tone="warn" icon={<TriangleAlertIcon />} testId="fact-check-banner">
          <strong>{state === 'timeout' ? `It did not finish in ${check.timeout_s} s.` : 'It stopped with an error.'}</strong>{' '}
          {check.last_output ? <code className="font-mono text-xs break-all">{check.last_output.slice(-300)}</code> : 'No output.'}
          <span className="mt-1 block text-xs text-muted-foreground">Nothing was concluded from it. Run it again; it is free.</span>
        </Banner>
      )}
      <code className="rounded bg-muted px-2 py-1.5 font-mono text-xs break-all whitespace-pre-wrap" data-testid="fact-check-script">{check.script}</code>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="text-muted-foreground">Expected</dt><dd>{expected(check)}</dd>
        <dt className="text-muted-foreground">Last result</dt><dd data-testid="fact-check-result">{running ? 'running' : check.last_result ?? 'not run'}</dd>
        <dt className="text-muted-foreground">Ran</dt><dd>{check.last_at ? dayLabel(check.last_at) : 'never'}</dd>
      </dl>
      {runError && <p role="alert" className="text-sm text-destructive" data-testid="fact-check-run-error">{runError}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" variant="outline" size="sm" onClick={onRun} disabled={running} data-testid="fact-check-run" className="max-md:h-11">
          {running ? 'Running…' : 'Run again · free'}
        </Button>
        <p className="text-xs text-muted-foreground">The Challenger may write and run fact checks on its own. Each is reported here.</p>
      </div>
    </section>
  )
}
