import { useState } from 'react'
import { Link } from 'react-router'
import { LoaderCircleIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { TipVerdictKey, TipVerdictRow } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useCorrection } from './tipHooks'
import { VERDICT_LABEL } from './tipLib'

const VERDICT_CLS: Record<TipVerdictKey, string> = {
  too_low: 'border-status-warn-text/40 text-status-warn-text',
  too_high: 'border-status-warn-text/40 text-status-warn-text',
  right: 'border-status-ok-text/40 text-status-ok-text',
  cant_tell: 'text-muted-foreground',
}
const SHOWN = 10
const field = 'h-9 min-w-0 rounded-md border bg-background px-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring max-md:h-11'

export function VerdictBadge({ verdict, testid }: { verdict: TipVerdictKey; testid?: string }) {
  return <span data-testid={testid} className={cn('inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-xs font-medium', VERDICT_CLS[verdict])}>{VERDICT_LABEL[verdict]}</span>
}

/** The owner's correction of one verdict: a verdict and a one-line note; it wins over the rule and can be taken back. */
function Correction({ repo, row }: { repo: string; row: TipVerdictRow }) {
  const [open, setOpen] = useState(false)
  const [verdict, setVerdict] = useState<TipVerdictKey>(row.correction?.verdict ?? row.rule_verdict)
  const [note, setNote] = useState(row.correction?.note ?? '')
  const { save, takeBack } = useCorrection(repo)
  const busy = save.isPending || takeBack.isPending
  const err = save.error ?? takeBack.error
  const c = row.correction
  return (
    <div className="mt-2 flex flex-col gap-2 border-t pt-2 text-sm" data-testid="tip-correction">
      {c && (
        <p data-testid="tip-corrected">
          <strong>You corrected it to {VERDICT_LABEL[c.verdict]}.</strong> The rule said {VERDICT_LABEL[row.rule_verdict]}.{c.note && <> “{c.note}”</>}
        </p>
      )}
      {open ? (
        <form
          className="flex flex-col gap-2 sm:flex-row sm:items-center"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate({ ticket: row.ticket, seq: row.seq, verdict, note: note.trim() }, { onSuccess: () => setOpen(false) })
          }}
        >
          <label className="sr-only" htmlFor={`v-${row.ref}`}>Verdict for #{row.ticket}</label>
          <select id={`v-${row.ref}`} data-testid="tip-correction-verdict" className={field} value={verdict} onChange={(e) => setVerdict(e.target.value as TipVerdictKey)}>
            {(Object.keys(VERDICT_LABEL) as TipVerdictKey[]).map((k) => <option key={k} value={k}>{VERDICT_LABEL[k]}</option>)}
          </select>
          <label className="sr-only" htmlFor={`n-${row.ref}`}>Why, in one line</label>
          <Input id={`n-${row.ref}`} data-testid="tip-correction-note" className="min-w-0 sm:flex-1" maxLength={300} placeholder="Why? (for example: the ticket was unclear, not hard)" value={note} onChange={(e) => setNote(e.target.value)} />
          <div className="flex gap-2">
            <Button type="submit" size="sm" data-testid="tip-correction-save" disabled={busy} className="max-md:min-h-11 max-sm:flex-1">
              {save.isPending && <LoaderCircleIcon aria-hidden className="animate-spin" />}Save
            </Button>
            <Button type="button" size="sm" variant="ghost" disabled={busy} className="max-md:min-h-11 max-sm:flex-1" onClick={() => setOpen(false)}>Cancel</Button>
          </div>
        </form>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button type="button" size="sm" variant="outline" data-testid="tip-correct" className="max-md:min-h-11" onClick={() => setOpen(true)}>{c ? 'Change my correction' : 'Correct the verdict'}</Button>
          {c && (
            <Button type="button" size="sm" variant="ghost" data-testid="tip-take-back" disabled={busy} className="max-md:min-h-11" onClick={() => takeBack.mutate({ ticket: row.ticket, seq: row.seq })}>
              {takeBack.isPending && <LoaderCircleIcon aria-hidden className="animate-spin" />}Take it back
            </Button>
          )}
        </div>
      )}
      {err && <p role="alert" data-testid="tip-correction-error" className="text-status-fail-text">{err instanceof Error ? err.message : 'Could not save the correction.'}</p>}
    </div>
  )
}

function Row({ repo, row }: { repo: string; row: TipVerdictRow }) {
  return (
    <li data-testid="tip-row" data-ref={row.ref} className="min-w-0 rounded-lg border bg-background/40 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="min-w-0 break-words text-sm font-medium">
          <Link className="inline-flex items-center underline-offset-2 hover:underline touch-target" to={repoPath(repo, `/runs/${encodeURIComponent(row.ticket)}/${row.seq}`)}>#{row.ticket}</Link>
          {row.title && <span className="font-normal"> {row.title}</span>}
        </p>
        <VerdictBadge verdict={row.verdict} testid="tip-verdict" />
      </div>
      <p className="mt-1 text-sm" data-testid="tip-tip"><strong>Tip: {row.tip}</strong>{row.why && <span className="text-muted-foreground"> — {row.why}</span>}</p>
      <p className="text-xs text-muted-foreground" data-testid="tip-ran">Ran: {row.ran ?? 'no Coder step with a model'} · {row.counted_rounds} {row.counted_rounds === 1 ? 'round counts' : 'rounds count'}</p>
      {row.rounds.length > 0 && (
        <ol className="mt-1 space-y-0.5 text-xs" data-testid="tip-rounds">
          {row.rounds.map((r) => (
            <li key={r.n} data-testid="tip-round" className={cn(!r.counts && 'text-muted-foreground')}>
              Round {r.n}: {r.text}{!r.counts && <em> (does not count)</em>}
            </li>
          ))}
        </ol>
      )}
      <p className="mt-1 text-sm" data-testid="tip-reason">{row.reason}</p>
      <Correction key={`${row.correction?.at ?? ''}`} repo={repo} row={row} />
    </li>
  )
}

/** One card per run with a tip: the tip and why, what ran, the rounds and their causes, and the verdict in words. */
export function TipVerdictList({ repo, rows }: { repo: string; rows: TipVerdictRow[] }) {
  const [all, setAll] = useState(false)
  const shown = all ? rows : rows.slice(0, SHOWN)
  return (
    <div data-testid="tip-verdicts" className="space-y-2">
      <ul className="space-y-2">{shown.map((r) => <Row key={r.ref} repo={repo} row={r} />)}</ul>
      {rows.length > SHOWN && (
        <Button type="button" variant="outline" size="sm" data-testid="tip-show-all" className="max-md:min-h-11" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? `Show the newest ${SHOWN}` : `Show all ${rows.length} runs`}
        </Button>
      )}
    </div>
  )
}
