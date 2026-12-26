// The Finish popup (#950): never blocked. It lists only what is missing, each with its fix inline, offers the recommended
// choices (approve the screens, the Coder decides the rest), and once nothing is missing hands over to FinishDialog,
// which splits into tickets and ends with the links.
import { useEffect, useState } from 'react'
import { CheckCircle2Icon, Loader2Icon, SparklesIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { DisabledReason } from '@/components/hint'
import type { FinishGate, Pin, ScreensState } from '@/lib/api/types'
import { approvable, approvedTotal, cardsOf, failLine, statesWithoutShot, unknownScreenPins } from './approveModel'
import { ApplyFirst, DroppedLine } from './DropNotices'
import { ReopenApplyConfirm } from './ReopenApplyConfirm'
import { DOCS_LIMIT_MB, docsMb, FinishDialog } from './FinishDialog'
import { useApplyChanges, useDecideFindings, useShotOverride, useUndoDrop } from './hooks'
import { OpenQuestions } from './OpenQuestions'
import { GATE_FIXES } from './gateFixes'
import { FIX, type FocusTarget } from './studioSteps'
import { useApproveMany } from './useApproveMany'

export interface FinishState {
  briefApproved: boolean
  openQuestions: number
  busy: boolean
}

/** Nothing is missing: the gate lets Finish through and no job runs. */
export const isClear = (gate: FinishGate | undefined, busy: boolean) => gate?.can_finish === true && !busy

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

function Row({ id, title, children }: { id: string; title: string; children?: React.ReactNode }) {
  return (
    <li data-testid={`fix-${id}`} className="space-y-2 rounded-lg border p-3">
      <p className="text-sm font-medium">{title}</p>
      {children}
    </li>
  )
}

function MissingShotFix({ number, option, version, shots }: {
  number: number; option: string; version: string; shots: NonNullable<FinishGate['missing_shots']>
}) {
  const override = useShotOverride(number, option, version)
  const [reasons, setReasons] = useState<Record<string, string>>({})
  return (
    <ul className="space-y-2">
      {shots.map((m) => {
        const key = `${m.screen} · ${m.state}`
        const reason = (reasons[key] ?? '').trim()
        return (
          <li key={key} className="space-y-1.5">
            <p className="break-words text-sm [overflow-wrap:anywhere]">{m.screen} · {m.state}</p>
            <Input
              value={reasons[key] ?? ''} maxLength={500} placeholder="Why it needs no screenshot" aria-label={`Reason for ${key}`}
              onChange={(e) => setReasons((r) => ({ ...r, [key]: e.target.value }))} data-testid="fix-shot-reason" className="max-md:h-11"
            />
            <DisabledReason reason={reason === '' ? 'Say why it needs no screenshot.' : null}>
              <Button
                size="sm" variant="outline" className="max-md:h-11" data-testid="fix-shot-override" disabled={reason === '' || override.isPending}
                onClick={() => override.mutate({ body: { screen: m.screen, state: m.state, reason } })}
              >
                Override
              </Button>
            </DisabledReason>
          </li>
        )
      })}
    </ul>
  )
}

export function FinishPopup({ open, onOpenChange, number, option, version, gate, screens, pins, state, onGo, onDone }: {
  open: boolean; onOpenChange: (o: boolean) => void; number: number; option: string
  /** the latest version */
  version: string
  gate: FinishGate | undefined; screens: ScreensState | undefined; pins: Pin[]
  state: FinishState
  /** open a step of the studio (the popup closes) */
  onGo: (target: FocusTarget) => void
  onDone: () => void
}) {
  const [stage, setStage] = useState<'fixes' | 'recommended' | 'split'>('fixes')
  const many = useApproveMany(number, option)
  const decide = useDecideFindings(number, option, version)
  const apply = useApplyChanges(number, option)
  const undo = useUndoDrop(number, option)
  const clear = isClear(gate, state.busy)
  // #1414: guesses nobody answered are listed before Finish; they never block it
  const unanswered = gate?.open_assumptions ?? []
  const straight = clear && unanswered.length === 0
  // opening with nothing missing goes straight to the split; closing resets
  useEffect(() => {
    if (!open) setStage('fixes')
    else if (straight) setStage((s) => (s === 'fixes' ? 'split' : s))
  }, [open, straight])

  const cards = cardsOf(screens, gate)
  // a screen with approved changes that are not applied yet is not approved here: they come first (#1413)
  const toApprove = cards.filter((c) => approvable(c) && c.approvedItems === 0)
  const toApply = approvedTotal(cards)
  // "approved already" is true only when no card waits for a screenshot or an open item
  const allSettled = cards.every((c) => c.kind === 'approved' || c.kind === 'not-needed')
  const missingShots = gate?.missing_shots ?? []
  // a version with no screenshots at all: the gate lists nothing, but no screen can be approved
  const noShots = screens?.shots_status !== undefined && screens.shots_status !== 'ok' ? statesWithoutShot(screens, gate) : 0
  const proposed = pins.filter((p) => p.status === 'proposed')
  const open_ = pins.filter((p) => p.status === 'proposed' || p.status === 'approved')
  const known = (state.busy ? 1 : 0) + (state.briefApproved ? 0 : 1) + state.openQuestions + toApprove.length + toApply + missingShots.length + noShots + open_.length
  // what the server blocks on that none of the rows above fixes: each kind has a row with its message and a button (gateFixes.ts)
  const shown: Record<string, boolean> = {
    job: state.busy, questions: state.briefApproved && state.openQuestions > 0, apply: toApply > 0, screens: toApprove.length > 0, shots: missingShots.length > 0,
  }
  const items = gate?.items ?? []
  const other = items.filter((i) => { const row = GATE_FIXES[i.kind]?.row; return !(row !== null && row !== undefined && shown[row]) })
  // a gate from an older server has no kinds: its blockers are shown as plain rows when nothing else explains them
  const plain = items.length === 0 ? (gate?.blockers ?? []).filter(() => known === 0) : []
  // what recommended choices cannot settle (only screens are decided), so the user stays in the fixes
  const still = [
    ...(state.busy ? ['a running job'] : []),
    ...(state.briefApproved ? [] : ['the brief to approve']),
    ...(state.openQuestions > 0 ? [plural(state.openQuestions, 'open question', 'open questions')] : []),
    ...(toApply > 0 ? [`${plural(toApply, 'approved change', 'approved changes')} to apply`] : []),
    ...(missingShots.length > 0 ? [plural(missingShots.length, 'state with no screenshot', 'states with no screenshot')] : []),
    ...(noShots > 0 ? [plural(noShots, 'state with no screenshot yet', 'states with no screenshot yet')] : []),
    ...(open_.length > 0 ? [plural(open_.length, 'open change', 'open changes')] : []),
    ...other.map((i) => i.message),
    ...plain,
  ]

  if (stage === 'split') {
    return <FinishDialog open={open} onOpenChange={onOpenChange} number={number} option={option} onDone={onDone} docsNotice={gate?.docs_notice} docsBytes={gate?.docs_bytes} />
  }
  const approveAndFinish = async () => {
    if (!(await many.run(toApprove.map((c) => c.screen)))) return
    // never go to the split with a known blocker: the fixes list shows what is left
    setStage(still.length === 0 ? 'split' : 'fixes')
  }
  const go = (target: FocusTarget) => { onOpenChange(false); onGo(target) }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="finish-popup" className="max-h-[90dvh] overflow-y-auto sm:max-w-xl">
        {stage === 'fixes' ? (
          <>
            <DialogHeader>
              <DialogTitle>{clear ? 'Ready to finish' : 'Before you finish'}</DialogTitle>
              <DialogDescription>
                {clear ? 'Nothing blocks Finish.' : 'Fix each item here, or use the recommended choices. Nothing is lost if you close this.'}
              </DialogDescription>
            </DialogHeader>
            <ul className="space-y-2" data-testid="fix-list">
              {state.busy && (
                <Row id="job" title="A job is running">
                  <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2Icon className="size-4 animate-spin" aria-hidden /> You can finish when it ends. This window updates by itself.</p>
                </Row>
              )}
              {!state.briefApproved && (
                <Row id="brief" title="The brief is not approved">
                  <Button size="sm" variant="outline" className="max-md:h-11" data-testid="fix-brief" onClick={() => go(FIX.brief)}>Open the brief</Button>
                </Row>
              )}
              {state.briefApproved && state.openQuestions > 0 && (
                <Row id="questions" title={plural(state.openQuestions, 'question needs', 'questions need') + ' your answer'}>
                  <OpenQuestions number={number} optionStands={option !== ''} filter="finish" id="finish-questions" />
                </Row>
              )}
              {toApply > 0 && (
                <Row id="apply" title="Approved changes are not in the demo yet">
                  <ApplyFirst
                    count={toApply} pending={apply.isPending} onApply={() => apply.mutate(version)}
                    why={state.busy ? 'A job is running. Wait for it to finish.' : null}
                  />
                  <ReopenApplyConfirm ask={apply.ask} pending={apply.isPending} onConfirm={() => apply.confirmReopen()} onCancel={apply.cancelReopen} />
                </Row>
              )}
              {toApprove.length > 0 && (
                <Row id="screens" title={`${plural(toApprove.length, 'screen', 'screens')} to approve`}>
                  <p className="break-words text-sm text-muted-foreground [overflow-wrap:anywhere]">{toApprove.map((c) => c.screen).join(', ')}</p>
                  <div className="flex flex-wrap gap-2">
                    <DisabledReason reason={state.busy ? 'A job is running. Wait for it to finish.' : null}>
                      <Button
                        size="sm" variant="outline" className="max-md:h-11" data-testid="fix-approve-screens" disabled={state.busy || many.running}
                        onClick={() => void many.run(toApprove.map((c) => c.screen))}
                      >
                        {many.running ? <Loader2Icon className="animate-spin" /> : <CheckCircle2Icon />} Approve {toApprove.length}
                      </Button>
                    </DisabledReason>
                    <Button size="sm" variant="ghost" className="max-md:h-11" onClick={() => go(FIX.screens)}>Look at them first</Button>
                  </div>
                  {many.progress?.failed && <p role="alert" data-testid="fix-approve-failed" className="break-words text-sm text-status-fail-text [overflow-wrap:anywhere]">{failLine(many.progress)}</p>}
                </Row>
              )}
              {missingShots.length > 0 && (
                <Row id="shots" title={`${plural(missingShots.length, 'state', 'states')} with no screenshot`}>
                  <MissingShotFix number={number} option={option} version={version} shots={missingShots} />
                  <Button size="sm" variant="ghost" className="max-md:h-11" onClick={() => go(FIX.shots)}>Fix on the screens</Button>
                </Row>
              )}
              {noShots > 0 && (
                <Row id="no-shots" title={`${plural(noShots, 'state has', 'states have')} no screenshot yet`}>
                  <p className="text-sm text-muted-foreground">{screens?.shots_status === 'running' ? 'They are being taken: this window updates by itself.' : 'Run the review or take the screenshots on the Approve step.'}</p>
                  <Button size="sm" variant="ghost" className="max-md:h-11" onClick={() => go(FIX.shots)}>Open the screens</Button>
                </Row>
              )}
              {open_.length > 0 && (
                <Row id="changes" title={plural(open_.length, 'open change', 'open changes')}>
                  {unknownScreenPins(pins).length > 0 && (
                    <p data-testid="fix-unknown-screen" className="text-sm text-muted-foreground">
                      {plural(unknownScreenPins(pins).length, 'change is', 'changes are')} not on a known screen: choose the screen in Refine or on the Approve step.
                    </p>
                  )}
                  <div className="flex flex-wrap gap-2">
                    <DisabledReason reason={proposed.length === 0 ? 'Only changes still to decide can be handed to the Coder.' : state.busy ? 'A job is running. Wait for it to finish.' : null}>
                      <Button
                        size="sm" variant="outline" className="max-md:h-11" data-testid="fix-changes-coder" disabled={proposed.length === 0 || state.busy || decide.isPending}
                        onClick={() => decide.mutate({ action: 'carry', pin_ids: proposed.map((p) => p.id) })}
                      >
                        Coder decides
                      </Button>
                    </DisabledReason>
                    <Button size="sm" variant="ghost" className="max-md:h-11" onClick={() => go(FIX.changes)}>Open in Refine</Button>
                  </div>
                </Row>
              )}
              {other.map((i) => {
                const fix = GATE_FIXES[i.kind]
                return (
                  <Row key={`${i.kind}:${i.message}`} id={i.kind} title={i.message}>
                    {fix?.wait && <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2Icon className="size-4 animate-spin" aria-hidden /> Wait for it to finish: this window updates by itself.</p>}
                    {fix && <Button size="sm" variant="outline" className="max-md:h-11" data-testid={`fix-${i.kind}-go`} onClick={() => go(fix.target)}>{fix.button}</Button>}
                  </Row>
                )
              })}
              {plain.map((b) => <Row key={b} id="other" title={b}><Button size="sm" variant="outline" className="max-md:h-11" onClick={() => go(FIX.screens)}>Open the screens</Button></Row>)}
            </ul>
            {screens?.dropped && (
              <DroppedLine dropped={screens.dropped} why={state.busy ? 'A job is running. Wait for it to finish.' : null} pending={undo.isPending} onUndo={() => undo.mutate(screens.dropped!.batch)} />
            )}
            {unanswered.length > 0 && (
              <div data-testid="popup-assumptions" className="space-y-2 rounded-lg border border-status-warn/40 bg-status-warn/5 p-3 text-sm">
                <p className="font-medium">{plural(unanswered.length, 'assumption', 'assumptions')} nobody answered</p>
                <p className="text-xs text-muted-foreground">
                  If you go on, the build tickets list them as “Not checked”: a guess to verify, never a rule.
                </p>
                <ul className="space-y-1 text-xs">
                  {unanswered.map((a) => (
                    <li key={a.id} data-testid="popup-assumption" className="break-words [overflow-wrap:anywhere]">
                      {a.text}{a.screen ? <span className="text-muted-foreground"> ({a.screen})</span> : null}
                    </li>
                  ))}
                </ul>
                <Button size="sm" variant="outline" className="max-md:h-11" data-testid="fix-assumptions" onClick={() => go(FIX.assumptions)}>Answer them in Refine</Button>
              </div>
            )}
            {gate?.docs_bytes != null && (
              <p data-testid="popup-docs-size" className="text-xs text-muted-foreground">Docs PR: {docsMb(gate.docs_bytes)} MB of {DOCS_LIMIT_MB} MB</p>
            )}
            {gate?.docs_notice && <p data-testid="popup-docs-notice" role="status" className="text-xs text-status-warn-text">{gate.docs_notice}</p>}
            <DialogFooter className="max-md:flex-col">
              <Button variant="outline" className="max-md:h-11" data-testid="finish-not-yet" onClick={() => onOpenChange(false)}>Not yet</Button>
              {clear ? (
                <Button className="max-md:h-11" data-testid="finish-continue" onClick={() => setStage('split')}>Continue to tickets</Button>
              ) : (
                <DisabledReason reason={state.busy ? 'A job is running. You can finish when it ends. This window updates by itself.' : null}>
                  <Button className="max-md:h-11" data-testid="finish-recommended" disabled={state.busy} onClick={() => setStage('recommended')}>
                    <SparklesIcon /> Use the recommended choices and finish
                  </Button>
                </DisabledReason>
              )}
            </DialogFooter>
          </>
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>Recommended choices</DialogTitle>
              <DialogDescription>Here is what will be decided for you. You can still edit the tickets before they are created.</DialogDescription>
            </DialogHeader>
            <ul data-testid="recommended-list" className="space-y-1.5 text-sm">
              <li data-testid="recommended-approve">
                {toApprove.length > 0
                  ? `Approve ${plural(toApprove.length, 'screen', 'screens')}: ${toApprove.map((c) => c.screen).join(', ')}.`
                  : allSettled
                    ? 'All screens are approved already.'
                    : 'No screen can be approved yet: they have no screenshots.'}
              </li>
              {still.length > 0 && (
                <li data-testid="recommended-still">Still needed from you before you can finish: {still.join(', ')}. Fix them in the list; they are not decided for you.</li>
              )}
            </ul>
            <p data-testid="recommended-cost" className="rounded-md bg-muted/50 px-3 py-2 text-xs text-muted-foreground">
              Drafting the split takes a minute or two and counts against the design budget.
            </p>
            {many.progress?.failed && <p role="alert" data-testid="recommended-failed" className="break-words text-sm text-status-fail-text [overflow-wrap:anywhere]">{failLine(many.progress)}</p>}
            <DialogFooter className="max-md:flex-col">
              <Button variant="outline" className="max-md:h-11" disabled={many.running} onClick={() => setStage('fixes')}>Back</Button>
              <Button className="max-md:h-11" data-testid="finish-recommended-go" disabled={many.running || state.busy} onClick={() => void (toApprove.length === 0 && still.length > 0 ? setStage('fixes') : approveAndFinish())}>
                {many.running && <Loader2Icon className="animate-spin" />}
                {toApprove.length > 0 ? `Approve ${plural(toApprove.length, 'screen', 'screens')}${still.length === 0 ? ' and finish' : ''}` : still.length === 0 ? 'Finish' : 'Back to the list'}
              </Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
