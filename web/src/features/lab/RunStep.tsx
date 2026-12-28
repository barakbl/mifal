import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { Button } from '@/components/ui/button'
import { formatCost } from '@/lib/format-run'
import type { LabExperimentDetail, LabListItem, LabProgress } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useLargerBudget } from './hooks'
import { ScreenOnly } from './print'
import { canRaiseBudget, pauseSentence, SELF_RESOLVING, statusLine } from './lib'
import { StopBox } from './StopBox'

const BTN = 'h-9 px-3 max-md:h-11 pointer-coarse:h-11'
const SQUARE = 'size-[1.125rem] shrink-0 rounded-[3px] border'
/** A diagonal line corner to corner, drawn by the gradient so it needs no extra element. */
const CROSSED = 'bg-[linear-gradient(to_top_right,transparent_calc(50%-0.75px),currentColor_calc(50%-0.75px),currentColor_calc(50%+0.75px),transparent_calc(50%+0.75px))]'

function Swatch({ kind, small }: { kind: 'done' | 'out' | 'later'; small?: boolean }) {
  return (
    <span
      aria-hidden
      data-square={kind}
      className={cn(
        SQUARE,
        small && 'size-3.5',
        kind === 'done' && 'border-primary bg-primary',
        kind === 'out' && cn('border-muted-foreground/70 text-muted-foreground', CROSSED),
        kind === 'later' && 'border-muted-foreground/60 bg-background',
      )}
    />
  )
}

/** One square per ticket: done filled, left out crossed, still to come an empty outline. Counts only, never a number of the measure. */
function Tickets({ p, own }: { p: LabProgress; own: boolean }) {
  const sequence: ('done' | 'out' | 'later')[] = [
    ...Array<'done'>(p.counted).fill('done'),
    ...Array<'out'>(p.left_out).fill('out'),
    ...Array<'later'>(p.to_come).fill('later'),
  ]
  const label = `${p.counted} done, ${p.left_out} left out, ${p.to_come} still to come`
  return (
    <>
      <div role="img" aria-label={label} data-testid="lab-squares" className="mt-3 flex flex-wrap gap-1">
        {sequence.map((kind, i) => <Swatch key={i} kind={kind} />)}
      </div>
      <ul aria-hidden className="mt-3 flex list-none flex-wrap gap-x-4 gap-y-1 p-0 text-sm">
        <li className="flex items-center gap-1.5"><Swatch kind="done" small />{p.counted} done</li>
        {p.left_out > 0 ? <li className="flex items-center gap-1.5"><Swatch kind="out" small />{p.left_out} left out</li> : null}
        <li className="flex items-center gap-1.5"><Swatch kind="later" small />{p.to_come} still to come</li>
      </ul>
      {p.left_out > 0 ? <p className="mt-3 text-sm text-muted-foreground">{own ? 'A case is left out when a command or the score failed twice. It counts for neither side.' : 'A ticket is left out when one side gave no plan. It counts for neither side.'}</p> : null}
    </>
  )
}

/** The money spent against the most the experiment may spend: a thin dark fill on a muted track. */
function Spend({ e }: { e: LabExperimentDetail }) {
  const spent = e.budget?.spent_usd ?? 0
  const max = e.budget_usd ?? e.budget?.limit_usd ?? null
  const width = max && max > 0 ? Math.min(100, Math.max(0, (spent / max) * 100)) : 0
  return (
    <div className="mt-6" data-testid="lab-spend">
      <div className="flex items-baseline justify-between gap-3">
        <p className="tabular-nums"><strong className="font-semibold">{formatCost(spent)}</strong> spent</p>
        {max != null ? <p className="text-muted-foreground tabular-nums">at most {formatCost(max)}</p> : null}
      </div>
      {max != null ? (
        <div
          role="progressbar"
          aria-label="Money spent of the most this experiment may spend"
          aria-valuemin={0}
          aria-valuemax={max}
          aria-valuenow={Math.min(spent, max)}
          aria-valuetext={`${formatCost(spent)} of at most ${formatCost(max)}`}
          className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted"
        >
          <div className="h-full rounded-full bg-foreground" style={{ width: `${width}%` }} />
        </div>
      ) : null}
    </div>
  )
}

/** The newer version (or, for a replication, the newer draft of the same original) that the list already has, if any. */
function newerOf(e: LabExperimentDetail, items: LabListItem[] | undefined): LabListItem | undefined {
  if (!items) return undefined
  if (e.replicates != null) return items.filter((x) => x.replicates === e.replicates && x.id > e.id && x.state === 'draft').sort((a, b) => b.id - a.id)[0]
  return items.find((x) => x.previous_id === e.id)
}

/** The button of a budget pause: a draft with the plan of this experiment, opened at "Size and limit". Spends nothing; this experiment stays paused. */
function LargerBudget({ repo, e, items }: { repo: string; e: LabExperimentDetail; items: LabListItem[] | undefined }) {
  const make = useLargerBudget(repo, e)
  const navigate = useNavigate()
  const newer = newerOf(e, items)
  const what = e.replicates != null ? 'replication' : 'version'
  if (newer) {
    return (
      <p className="mt-3">
        <Link data-action="open-new-draft" to={repoPath(repo, newer.state === 'draft' ? `/lab/new?edit=${newer.id}` : `/lab/${newer.id}`)} className="font-medium text-primary underline underline-offset-4 outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
          {newer.state === 'draft' ? 'Open the new draft' : `Open the new ${what}`}
        </Link>
      </p>
    )
  }
  const onClick = () => make.mutate(undefined, { onSuccess: (draft) => void navigate(repoPath(repo, `/lab/new?edit=${draft.id}`)) })
  return (
    <div className="mt-3">
      <Button id="larger-budget" type="button" onClick={onClick} disabled={make.isPending} className={BTN}>
        {e.replicates != null ? 'New replication with a larger budget' : 'New version with a larger budget'}
      </Button>
      <p className="mt-2 text-sm text-muted-foreground">It saves a draft and spends nothing. This experiment stays paused.</p>
      {make.error ? <p role="alert" data-testid="lab-new-version-error" className="mt-2 font-mono text-xs break-words text-destructive [overflow-wrap:anywhere]">{make.error.message}</p> : null}
    </div>
  )
}

/** Why a paused experiment waits or stands still: a dashed box with the title, the plain sentence and what the owner has to do (R88). */
function PauseBox({ repo, e, items }: { repo: string; e: LabExperimentDetail; items: LabListItem[] | undefined }) {
  return (
    <div role="status" data-testid="lab-pause" data-code={e.pause_code} className="mb-6 rounded-lg border border-dashed p-4">
      <p className="font-semibold">{statusLine(e)}</p>
      <p className="mt-1">{pauseSentence(e)}</p>
      {SELF_RESOLVING.includes(e.pause_code) ? <p className="mt-2 text-sm text-muted-foreground">You do not have to do anything.</p> : null}
      {canRaiseBudget(e) ? <ScreenOnly><LargerBudget repo={repo} e={e} items={items} /></ScreenOnly> : null}
    </div>
  )
}

/**
 * The Run step of a running or paused experiment (#1420): why it waits (if it does), how many tickets are done, the money against the
 * most it may spend, and Stop. Counts only: no result and no plan of a ticket is on this page before the experiment ends (R43).
 */
export function RunStep({ repo, e, items, onStop, stopping, stopError }: {
  repo: string
  e: LabExperimentDetail
  items: LabListItem[] | undefined
  onStop: (reason: string) => void
  stopping: boolean
  stopError: string
}) {
  const [stopOpen, setStopOpen] = useState(false)
  const button = useRef<HTMLButtonElement>(null)
  const back = useRef(false)
  const paused = e.state === 'paused'
  const p = e.progress

  // the Stop button gets the focus back when the box closes
  useEffect(() => {
    if (!stopOpen && back.current) { back.current = false; button.current?.focus() }
  }, [stopOpen])
  const close = () => { back.current = true; setStopOpen(false) }

  return (
    <div data-testid="lab-run">
      {paused ? <PauseBox repo={repo} e={e} items={items} /> : null}
      {p ? (
        <>
          <p className="text-xl font-semibold tabular-nums" data-testid="lab-run-count">{p.counted} of {p.tickets} {e.own ? 'cases' : 'tickets'} done</p>
          <Tickets p={p} own={!!e.own} />
        </>
      ) : null}
      <Spend e={e} />
      <ScreenOnly><div className="mt-6">
        {stopOpen ? (
          <StopBox id={e.id} spent={e.budget ? formatCost(e.budget.spent_usd) : ''} paused={paused} pending={stopping} error={stopError} onStop={onStop} onClose={close} />
        ) : (
          <Button id="stop-experiment" ref={button} type="button" variant="outline" onClick={() => setStopOpen(true)} className={cn(BTN, 'text-destructive hover:text-destructive')}>Stop experiment</Button>
        )}
      </div></ScreenOnly>
    </div>
  )
}
