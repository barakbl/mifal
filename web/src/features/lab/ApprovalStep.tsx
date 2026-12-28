import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { formatCost } from '@/lib/format-run'
import type { LabExperimentDetail, LabListItem } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { formatLabDate, comparisonLine, estimateLine, missingWords, startLine } from './lib'
import { BeforeApproval } from './BeforeApproval'
import { Hypotheses, Known, Numbers, TheChange } from './PlanFacts'
import { ScreenOnly, usePrint } from './print'

const BTN = 'h-9 px-3 max-md:h-11 pointer-coarse:h-11'

/** A draft's Approval step (later): "Move to approval" and "Edit draft", or what is still missing and "Finish the draft" (R79, R83). */
export function DraftApproval({ repo, e, onMove, pending, error }: { repo: string; e: LabExperimentDetail; onMove: () => void; pending: boolean; error: string }) {
  const gaps = e.missing
  const edit = repoPath(repo, `/lab/new?edit=${e.id}`)
  return (
    <div>
      {gaps.length === 0 ? (
        <>
          <p className="text-muted-foreground">A draft spends nothing. You see the cost once more before you sign.</p>
          {e.before ? <BeforeApproval repo={repo} before={e.before} /> : null}
          <ScreenOnly>
            <div className="mt-3 flex flex-wrap gap-2">
              <Button id="ask-approval" type="button" onClick={onMove} disabled={pending} className={BTN}>Move to approval</Button>
              <Link id="edit-draft" data-action="edit-draft" to={edit} className="inline-flex h-9 items-center justify-center rounded-lg border border-border bg-background px-3 text-sm font-medium outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 max-md:h-11 pointer-coarse:h-11">Edit draft</Link>
            </div>
          </ScreenOnly>
        </>
      ) : (
        <>
          <p className="text-muted-foreground">Still missing: {missingWords(gaps)}. A draft spends nothing.</p>
          <ScreenOnly>
            <div className="mt-3">
              <Link id="finish-draft" data-action="edit-draft" to={edit} className="inline-flex h-9 items-center justify-center rounded-lg bg-primary px-3 text-sm font-medium text-primary-foreground outline-none hover:bg-primary/80 focus-visible:ring-3 focus-visible:ring-ring/50 max-md:h-11 pointer-coarse:h-11">Finish the draft</Link>
            </div>
          </ScreenOnly>
        </>
      )}
      {error ? <p role="alert" data-testid="lab-move-error" className="mt-3 font-mono text-xs break-words text-destructive [overflow-wrap:anywhere]">{error}</p> : null}
    </div>
  )
}

/**
 * A waiting experiment's Approval step: one bordered review sheet, and, after "Approve and sign", the tinted confirm box that says the
 * amount again. Nothing is sent before the second action (R49). "Not now" sends nothing: the experiment stays waiting for the owner.
 */
export function WaitingApproval({ e, items, onNotNow, onApprove, pending, error }: {
  e: LabExperimentDetail
  items: LabListItem[] | undefined
  onNotNow: () => void
  onApprove: () => void
  pending: boolean
  error: string
}) {
  const print = usePrint()
  const [confirming, setConfirming] = useState(false)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const approveRef = useRef<HTMLButtonElement>(null)
  const back = useRef(false)
  const [today] = useState(() => formatLabDate(new Date().toISOString()))

  // focus follows the box: its heading when it opens, the approve button when it closes
  useEffect(() => {
    if (confirming) headingRef.current?.focus()
    else if (back.current) { back.current = false; approveRef.current?.focus() }
  }, [confirming])

  const close = () => {
    if (pending) return
    back.current = true
    setConfirming(false)
  }
  const amount = e.budget_usd == null ? '—' : formatCost(e.budget_usd)

  if (confirming && !print) {
    const compare = comparisonLine(e)
    const tickets = e.tickets
    const est = e.estimate && e.estimate.usd != null ? ` The estimate is ${estimateLine(e.estimate).replace(/^About /, '')}.` : ''
    return (
      <div
        tabIndex={-1}
        data-testid="lab-confirm"
        onKeyDown={(ev) => { if (ev.key === 'Escape') { ev.stopPropagation(); close() } }}
        className="rounded-lg border bg-muted/50 p-4 outline-none sm:p-5"
      >
        <h4 id="confirm-title" ref={headingRef} tabIndex={-1} className="text-lg font-semibold outline-none">{e.own ? 'Run the two commands in the box?' : `Spend up to ${amount}?`}</h4>
        <p className="mt-2">{compare ? `${compare}${tickets ? ` on ${tickets} ${e.own ? 'cases' : 'tickets'}` : ''}.` : tickets ? `${tickets} ${e.own ? 'cases' : 'tickets'}.` : ''}{est}{e.own ? ' No model is called, so it costs nothing.' : ''}</p>
        <ul className="mt-3 list-disc space-y-1 pl-5">
          <li>The plan is locked and cannot be changed any more.</li>
          <li>{startLine(items, e.id)}</li>
          <li>You can stop it at any time. What is spent by then stays spent.</li>
        </ul>
        <p className="mt-3 text-sm text-muted-foreground">Signed by you on {today} when you approve.</p>
        {error ? <p role="alert" data-testid="lab-move-error" className="mt-3 font-mono text-xs break-words text-destructive [overflow-wrap:anywhere]">{error}</p> : null}
        <div className="mt-4 flex flex-wrap gap-2 max-sm:flex-col">
          <Button id="confirm-approve" type="button" onClick={onApprove} disabled={pending} className={BTN}>{e.own ? 'Approve and run' : `Approve up to ${amount}`}</Button>
          <Button id="cancel-approve" type="button" variant="outline" onClick={close} disabled={pending} className={BTN}>Back to the review</Button>
        </div>
      </div>
    )
  }

  return (
    <div data-testid="lab-review" className="overflow-hidden rounded-lg border">
      <div className="grid gap-4 p-4 sm:p-5">
        <Known e={e} />
        <dl className="grid gap-4">
          <Hypotheses e={e} />
          <TheChange e={e} />
          <Numbers e={e} />
        </dl>
      </div>
      <div className="border-t bg-muted/50 p-4 sm:p-5">
        <div className="flex items-baseline justify-between gap-3 max-sm:flex-col max-sm:gap-1">
          <p className="text-base font-medium">The most it may spend</p>
          <p className="text-2xl font-bold tabular-nums sm:text-3xl" data-testid="lab-max-spend">{amount}</p>
        </div>
        <p className="mt-2 text-sm text-muted-foreground">mifal stops the experiment before it goes over this amount.</p>
        <ScreenOnly>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button id="approve" ref={approveRef} type="button" onClick={() => setConfirming(true)} className={BTN}>Approve and sign</Button>
            <Button id="not-now" type="button" variant="outline" onClick={onNotNow} className={BTN}>Not now</Button>
          </div>
          <p className="mt-3 text-sm text-muted-foreground">Not now leaves it waiting for you. Nothing is spent.</p>
        </ScreenOnly>
      </div>
    </div>
  )
}
