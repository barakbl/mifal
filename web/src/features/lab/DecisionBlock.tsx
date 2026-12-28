import { LoaderCircleIcon } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { Button, buttonVariants } from '@/components/ui/button'
import type { LabDecision, LabExperimentDetail } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { ErrorBox } from './ErrorBox'
import { DECISION_HINT, DECISIONS, OWN_DECISION_HINT, decisionText, decisionTitle, formatLabDate, REPEAT_HINT } from './lib'
import { usePrint } from './print'
import { RadioCards, TextAreaField } from './WizardFields'

const BTN = 'h-9 px-3 max-md:h-11 pointer-coarse:h-11'

export interface DecideMoves {
  onSave: (decision: LabDecision, note: string) => void
  pending: boolean
  /** the server's words when the save was refused or failed; '' when there is nothing to show */
  error: string
}

/**
 * "Repeat on other tickets": a link to the new-experiment form filled in from this experiment (R62, f9). It makes nothing and spends
 * nothing; a draft is written only by "Save draft" there. `busy` (a decision is being saved) turns it off for that moment.
 */
export function RepeatLink({ repo, id, busy }: { repo: string; id: number; busy?: boolean }) {
  return (
    <Link
      id="repeat"
      data-action="repeat"
      to={repoPath(repo, `/lab/new?repeat=${id}`)}
      aria-disabled={busy || undefined}
      onClick={(ev) => { if (busy) ev.preventDefault() }}
      className={cn(buttonVariants({ variant: 'outline' }), BTN, 'w-fit', busy && 'pointer-events-none opacity-50')}
    >
      Repeat on other tickets
    </Link>
  )
}

/** The Repeat link with its hint under it. */
export function RepeatAction({ repo, id, hint = REPEAT_HINT, busy }: { repo: string; id: number; hint?: string; busy?: boolean }) {
  if (usePrint()) return null
  return (
    <div className="grid justify-items-start gap-2">
      <RepeatLink repo={repo} id={id} busy={busy} />
      <p className="text-sm text-muted-foreground">{hint}</p>
    </div>
  )
}

/** The three choices, a note and "Save decision" (counted Trial). Nothing is chosen at first; saving without a choice says so and sends nothing. */
function DecisionForm({ repo, e, decide }: { repo: string; e: LabExperimentDetail; decide: DecideMoves }) {
  const [choice, setChoice] = useState('')
  const [note, setNote] = useState('')
  const [missing, setMissing] = useState(false)

  function submit(ev: FormEvent) {
    ev.preventDefault()
    if (decide.pending) return // a second press while a save runs sends nothing
    if (!choice) {
      setMissing(true)
      document.getElementById(`f-decision-${DECISIONS[0]}`)?.focus()
      return
    }
    decide.onSave(choice as LabDecision, note.trim())
  }

  return (
    <form noValidate onSubmit={submit} className="grid gap-4" aria-label="Your decision" data-testid="decision-form">
      <RadioCards
        name="decision"
        legend="Your decision"
        value={choice}
        onChange={(v) => { setChoice(v); setMissing(false) }}
        error={missing ? 'Choose one of the three.' : undefined}
        options={DECISIONS.map((d) => ({ value: d, title: decisionTitle(e, d), text: decisionText(d, !!e.own) }))}
      />
      <TextAreaField name="note" label="Note" optional rows={3} value={note} onChange={setNote} />
      {decide.error ? (
        <ErrorBox title="The decision was not saved." hint="Your choice and note are still here. Try to save again." message={decide.error} />
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Button id="save-decision" type="submit" disabled={decide.pending} className={BTN}>
          {decide.pending ? <><LoaderCircleIcon aria-hidden className="animate-spin" />Saving decision</> : 'Save decision'}
        </Button>
        {e.own ? null : <RepeatLink repo={repo} id={e.id} busy={decide.pending} />}
      </div>
      <p className="text-sm text-muted-foreground">{e.own ? OWN_DECISION_HINT : DECISION_HINT}</p>
    </form>
  )
}

/** The date the decision was written down: the move to `decided`, else the last change. */
function writtenOn(e: LabExperimentDetail): string {
  const at = e.events?.find((ev) => ev.to_state === 'decided')?.at ?? e.updated
  return formatLabDate(at)
}

/**
 * What the owner does with an ended experiment, under the verdict (#1422): a counted Trial offers the decision, a decided one shows it
 * (no editable choice), a self-check has nothing to decide. All three can repeat the experiment on other tickets.
 */
export function DecisionBlock({ repo, e, decide }: { repo: string; e: LabExperimentDetail; decide: DecideMoves }) {
  const print = usePrint()
  if (e.self_check) {
    return (
      <section className="grid gap-3 border-t pt-5" data-testid="self-check-note">
        <h4 className="font-semibold">Nothing to decide</h4>
        <p className="text-muted-foreground">A self-check tests the Lab, not a setting. It is not counted as a Trial.</p>
        <RepeatAction repo={repo} id={e.id} />
      </section>
    )
  }
  if (e.mode !== 'trial') return null
  if (e.state === 'counted') {
    if (print) return null // the form to decide is an action: an undecided Trial has nothing to print
    return (
      <section className="grid gap-3 border-t pt-5" data-testid="decision-block" data-decision="open">
        <DecisionForm repo={repo} e={e} decide={decide} />
      </section>
    )
  }
  if (e.state !== 'decided') return null
  const date = writtenOn(e)
  return (
    <section className="grid gap-3 border-t pt-5" data-testid="decision-block" data-decision={e.decision ?? ''}>
      <h4 className="font-semibold">Your decision</h4>
      {e.decision ? <p data-testid="decision-choice" className="text-lg font-semibold">{decisionTitle(e, e.decision)}</p> : null}
      {e.decision_note ? <p data-testid="decision-note" className="text-lg whitespace-pre-line [overflow-wrap:anywhere]">{e.decision_note}</p> : null}
      {date ? <p className="text-sm text-muted-foreground">Written down on {date}.</p> : null}
      {e.own ? null : <RepeatAction repo={repo} id={e.id} />}
    </section>
  )
}
