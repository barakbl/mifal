import { CheckCircle2Icon, FlaskConicalIcon, ShieldQuestionIcon, TimerOffIcon, TriangleAlertIcon, XIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import type { FactCheckDetail } from '@/lib/api/types'
import { Banner } from '../Banners'
import { cn } from '@/lib/utils'
import { dayLabel, dayTimeLabel } from '../lib'

const TITLE: Record<string, { text: string; icon: ReactNode }> = {
  holds: { text: 'Holds: the claim is still true', icon: <CheckCircle2Icon className="size-4 text-emerald-600" aria-hidden /> },
  flipped: { text: 'Flipped: the claim is no longer true', icon: <XIcon className="size-4 text-red-600" aria-hidden /> },
  error: { text: 'Error: the fact check could not run', icon: <TriangleAlertIcon className="size-4 text-destructive" aria-hidden /> },
  timeout: { text: 'Error: the fact check timed out', icon: <TimerOffIcon className="size-4 text-destructive" aria-hidden /> },
}

/** The box takes the color of its result, Knowledge's colors (#1312 D14). */
const BOX: Record<string, string> = {
  holds: 'border-blue-300 dark:border-blue-500/40',
  flipped: 'border-red-300 dark:border-red-500/40',
  error: 'border-dashed border-red-300 dark:border-red-500/40',
  timeout: 'border-dashed border-red-300 dark:border-red-500/40',
}
const H = 'flex items-center gap-1.5 text-xs font-semibold tracking-wide text-muted-foreground uppercase [&_svg]:size-3.5'

const expected = (c: FactCheckDetail) => [`exit ${c.expect_exit}`, c.expect_contains && `output contains "${c.expect_contains}"`].filter(Boolean).join(', ')

/** The real output of the last run with its exit code: "same hash: 4f1c0a9 (exit 0)". */
function lastResult(c: FactCheckDetail): string {
  const last = c.history?.[0]
  const out = (c.last_output || last?.output_tail || '').trim().split('\n').slice(-1)[0]
  if (!c.last_result) return 'not run'
  return `${out || 'no output'}${last?.exit_code != null ? ` (exit ${last.exit_code})` : ''}`
}
/** When it ran and how long it took: "20 Dec, 09:14 · 2.1 s". */
function ranLine(c: FactCheckDetail): string {
  const ms = c.history?.[0]?.duration_ms
  return `${dayTimeLabel(c.last_at as string)}${ms ? ` · ${(ms / 1000).toFixed(1)} s` : ''}`
}

/** The fact check of a card: its state, the command, what it expects and what it saw. A failed run says why and offers Run again. */
export function FactCheckPanel({ check, running, runError, onRun, onAnswer, answering = false, linkedText }: {
  check: FactCheckDetail | null
  running: boolean
  runError: string | null
  onRun: () => void
  /** the owner's answer to a script that waits: true = Allow and run, false = Deny */
  onAnswer?: (allow: boolean) => void
  answering?: boolean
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
  if (check.approval !== 'approved') return <ApprovalPanel check={check} runError={runError} onAnswer={onAnswer} answering={answering} />
  const state = running ? 'running' : check.last_result ?? 'none'
  const title = running
    ? { text: 'The fact check is running', icon: <FlaskConicalIcon className="size-4 animate-pulse text-primary" aria-hidden /> }
    : TITLE[state] ?? { text: 'The fact check has not run yet', icon: <FlaskConicalIcon className="size-4 text-muted-foreground" aria-hidden /> }
  const failed = !running && (state === 'error' || state === 'timeout')
  return (
    <section aria-labelledby="fc-h" className="grid gap-2" data-testid="fact-check" data-state={state}>
      <h2 id="fc-h" className={H}><FlaskConicalIcon aria-hidden />Fact check</h2>
      <div className={cn('grid gap-3 rounded-xl border bg-card p-4', BOX[state])}>
      <p className="flex items-center gap-2 text-sm font-semibold" data-testid="fact-check-title">{title.icon}{title.text}</p>
      {failed && (
        <Banner tone="warn" icon={<TriangleAlertIcon />} testId="fact-check-banner">
          <strong>{state === 'timeout' ? `It did not finish in ${check.timeout_s} s.` : 'It stopped with an error.'}</strong>{' '}
          {check.last_output ? <code className="font-mono text-xs break-all">{check.last_output.slice(-300)}</code> : 'No output.'}
          <span className="mt-1 block text-xs text-muted-foreground">Nothing was concluded from it. Run it again; it is free.</span>
        </Banner>
      )}
      <code className="overflow-x-auto rounded bg-muted px-2 py-1.5 font-mono text-xs whitespace-pre" data-testid="fact-check-script">{check.script.split('\n')[0]}</code>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="text-muted-foreground">Expected</dt><dd>{check.proves || expected(check)}</dd>
        <dt className="text-muted-foreground">Last result</dt><dd className="font-mono text-xs break-words" data-testid="fact-check-result">{running ? 'running' : lastResult(check)}</dd>
        <dt className="text-muted-foreground">Ran</dt><dd data-testid="fact-check-ran">{check.last_at ? ranLine(check) : 'never'}</dd>
      </dl>
      {runError && <p role="alert" className="text-sm text-destructive" data-testid="fact-check-run-error">{runError}</p>}
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" variant="outline" size="sm" onClick={onRun} disabled={running} data-testid="fact-check-run" className="max-md:h-11">
          {running ? 'Running…' : 'Run again · free'}
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">{state === 'flipped' ? 'The Challenger may retire this note alone and will report it with Undo.' : 'The Challenger may write and run fact checks on its own. Each is reported here.'}</p>
      </div>
    </section>
  )
}

/** A script that has not been allowed (#1265): the sentence, the whole script as plain text, what it expects, Allow and Deny. */
function ApprovalPanel({ check, runError, onAnswer, answering }: {
  check: FactCheckDetail
  runError: string | null
  onAnswer?: (allow: boolean) => void
  answering: boolean
}) {
  const waiting = check.approval === 'waiting'
  return (
    <section aria-labelledby="fc-h" className="grid gap-3 rounded-xl border bg-card p-4" data-testid="fact-check" data-state={check.approval}>
      <h2 id="fc-h" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">Fact check</h2>
      <p className="flex items-center gap-2 text-sm font-semibold" data-testid="fact-check-title">
        <ShieldQuestionIcon className="size-4 text-amber-600" aria-hidden />
        {waiting ? 'Waiting for your approval. It has not run.' : 'Denied. It never runs.'}
      </p>
      {check.proves && <p className="text-sm break-words" data-testid="fact-check-proves">{check.proves}</p>}
      <pre
        className="max-h-[60vh] overflow-auto rounded bg-muted px-2 py-1.5 font-mono text-xs break-words whitespace-pre-wrap" tabIndex={0}
        aria-label="The whole script" data-testid="fact-check-script"
      >{check.script}</pre>
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        <dt className="text-muted-foreground">Expected</dt><dd>{expected(check)}</dd>
        <dt className="text-muted-foreground">Limit</dt><dd>{check.timeout_s} s</dd>
        {check.files.length > 0 && <><dt className="text-muted-foreground">Names</dt><dd className="font-mono text-xs break-all">{check.files.join(', ')}</dd></>}
        {!waiting && check.answered_at && <><dt className="text-muted-foreground">Denied</dt><dd>{dayLabel(check.answered_at)}{check.answered_by ? ` by ${check.answered_by}` : ''}</dd></>}
      </dl>
      <p className="text-xs text-muted-foreground">It runs with no network, in a clean copy of the repo with no installed packages, and can write only there. You allow exactly this script: if it changes, it waits again.</p>
      {runError && <p role="alert" className="text-sm text-destructive" data-testid="fact-check-run-error">{runError}</p>}
      {waiting && (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <Button type="button" size="sm" onClick={() => onAnswer?.(true)} disabled={answering || !onAnswer} data-testid="fact-check-allow" className="min-h-11 sm:min-h-0">
            {answering ? 'Working…' : 'Allow and run'}
          </Button>
          <Button type="button" size="sm" variant="outline" onClick={() => onAnswer?.(false)} disabled={answering || !onAnswer} data-testid="fact-check-deny" className="min-h-11 sm:min-h-0">
            Deny
          </Button>
        </div>
      )}
    </section>
  )
}
