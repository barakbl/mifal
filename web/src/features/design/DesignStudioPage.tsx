// The design studio at /r/:repo/design/:issue: the stage, the run budget, a canvas for demos and "Close design".
import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { useQueryClient } from '@tanstack/react-query'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router'
import { CircleAlertIcon, FlagIcon, Loader2Icon, PaletteIcon, WalletIcon, XIcon } from 'lucide-react'
import NotFound from '@/app/NotFound'
import { SiteHeader } from '@/components/site-header'
import {
  Breadcrumb, BreadcrumbItem, BreadcrumbLink, BreadcrumbList, BreadcrumbPage, BreadcrumbSeparator,
} from '@/components/ui/breadcrumb'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { usePageTitle } from '@/hooks/use-page-title'
import { HttpError, qk } from '@/lib/api/client'
import { repoPath, useRepoId } from '@/lib/repo'
import type { ChatMessage, Pin, ScreensState } from '@/lib/api/types'
import { BriefPanel } from './BriefPanel'
import { ChatDock } from './ChatDock'
import { useIsMobile } from '@/hooks/use-mobile'
import { ChatPanel } from './ChatPanel'
import { contextBadges, promptsFor } from './chatContext'
import { OpenQuestions } from './OpenQuestions'
import { needsOwner } from './questions'
import { OverflowMenu } from './OverflowMenu'
import { Canvas } from './Canvas'
import { RefineStep } from './RefineStep'
import { OptionCards } from './OptionCards'
import { FinishDialog } from './FinishDialog'
import { FinishPopup, type FinishState } from './FinishPopup'
import { ApproveGrid } from './ApproveGrid'
import { statesWithoutShot } from './approveModel'
import { Tour, TourButton } from './Tour'
import { TOUR_SKIPPED_TOAST, markTourSeen, tourSeen } from './tourSteps'
import { useAddSuggestion, useBrief, useCloseDesign, useDesign, useDesignChat, useFinishGate, useOptionsPlan, usePickOption, usePins, useScreens, useSendChat } from './hooks'
import { activeOptions, bringChoices, optionJobState, planFromState } from './options'
import { BudgetBar, RaiseBudgetDialog } from './BudgetBar'
import { FinishChecklist } from './FinishChecklist'
import { StudioStepper } from './StudioStepper'
import { STEPS, askedLock, checklistItems, deriveSteps, nextAction, shownStep, type FocusTarget, type StepId, type StudioInput } from './studioSteps'

export { budgetMeter } from './BudgetBar'

function CloseDesignDialog({ open, onOpenChange, number, onClosed }: {
  open: boolean; onOpenChange: (o: boolean) => void; number: number; onClosed: () => void
}) {
  const close = useCloseDesign(number, onClosed)
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="close-design-dialog">
        <DialogHeader>
          <DialogTitle>Close design</DialogTitle>
          <DialogDescription>
            Ends the run and closes #{number}. Nothing is created: no tickets, no pull request. The demos stay in the run folder.
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" className="max-md:h-11" onClick={() => onOpenChange(false)}>Keep designing</Button>
          <Button variant="destructive" className="max-md:h-11" data-testid="close-design-confirm" disabled={close.isPending} onClick={() => close.mutate()}>
            Close design
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/**
 * "Finish design": never greyed out. It opens the Finish popup, which lists what the server's finish gate still wants (each
 * with its fix inline) and, once nothing is missing, the split editor (FinishDialog). Non-blocking findings are carried into the tickets.
 */
function FinishDesign({ number, option, version, open, setOpen, onDone, screens, pins, state, onGo }: {
  number: number; option: string; version: string; open: boolean; setOpen: (o: boolean) => void; onDone: () => void
  screens: ScreensState | undefined; pins: Pin[]; state: FinishState; onGo: (target: FocusTarget) => void
}) {
  const gate = useFinishGate(number, option)
  const can = gate.data?.can_finish === true
  // a refetch on first load or right after a decision (which invalidates the gate query): say so instead of showing a
  // stale answer as if final. The silent 5 s poll is not shown, so the header does not blink.
  const qc = useQueryClient()
  const repo = useRepoId()
  const invalidated = qc.getQueryState(qk.finishGate(repo, number, option))?.isInvalidated === true
  const checking = gate.isFetching && !can && (gate.isLoading || invalidated)
  return (
    <div className="max-md:w-full">
      <Button className="max-md:h-11 max-md:w-full" data-testid="finish-design" aria-busy={checking} onClick={() => setOpen(true)}>
        <FlagIcon /> Finish design
      </Button>
      <p role="status" data-testid="finish-checking" hidden={!checking} className="mt-1 flex items-center gap-1.5 text-xs text-muted-foreground">
        {checking && <><Loader2Icon className="size-3 animate-spin" aria-hidden />Checking…</>}
      </p>
      {can && (gate.data?.carried ?? 0) > 0 && (
        <p data-testid="finish-carried" className="mt-1 text-xs text-muted-foreground md:max-w-64">
          {gate.data?.carried} non-blocking finding{gate.data?.carried === 1 ? '' : 's'} will be carried into the tickets.
        </p>
      )}
      <FinishPopup
        open={open} onOpenChange={setOpen} number={number} option={option} version={version} gate={gate.data} screens={screens} pins={pins}
        state={state} onGo={onGo} onDone={onDone}
      />
    </div>
  )
}

/** The no-UI path: the brief says no UI, so there is no demo and no review: the approved brief goes straight to tickets. */
function SplitIntoTickets({ number, approved, unanswered, open, setOpen, onDone }: {
  number: number; approved: boolean; unanswered: number; open: boolean; setOpen: (o: boolean) => void; onDone: () => void
}) {
  return (
    <div className="max-md:w-full">
      <Button className="max-md:h-11 max-md:w-full" data-testid="split-into-tickets" disabled={!approved || unanswered > 0} onClick={() => setOpen(true)}>
        <FlagIcon /> Split into tickets
      </Button>
      {!approved && <p data-testid="finish-blockers" className="mt-1 text-xs text-muted-foreground md:max-w-64">Approve the brief first.</p>}
      {approved && unanswered > 0 && (
        <p data-testid="finish-blockers" className="mt-1 text-sm text-status-warn-text md:max-w-64">
          <a href="#open-questions" data-testid="finish-blockers-link" className="underline underline-offset-2">
            {unanswered} open question{unanswered === 1 ? ' is' : 's are'} unanswered
          </a>: answer each, or set it to &quot;Coder decides&quot; (a dialog or window question needs your answer).
        </p>
      )}
      <FinishDialog open={open} onOpenChange={setOpen} number={number} option="a" onDone={onDone} />
    </div>
  )
}

/** Which step this is and what it is for: the guidance that stands in for an empty step. */
function StepHeading({ step }: { step: StepId }) {
  const n = STEPS.findIndex((x) => x.id === step)
  return (
    <header data-testid="step-guide" className="space-y-0.5">
      <p className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">Step {n + 1} · {STEPS[n].title}</p>
      <p className="text-sm text-muted-foreground">{STEPS[n].guide}</p>
    </header>
  )
}

/**
 * The chat dock of the studio: on every step. The chat is about one version of an option, so before one is built (Brief,
 * Options) the dock shows its example prompts with the input off and says why. `bring` are the other built options of the
 * round, so a message can bring an idea over from one of them, as in the focus view.
 */
function StudioChat({ number, option, version, step, screen, state, busy, needsPick, bring }: {
  number: number; option: string | null; version: string; step: StepId; screen: string; state: string; busy: boolean; needsPick: boolean
  bring: { id: string; label: string }[]
}) {
  const has = option !== null && version !== ''
  const chat = useDesignChat(number, option ?? '', version, has)
  const send = useSendChat(number, option ?? '', version)
  const addSuggestion = useAddSuggestion(number, option ?? '', version)
  const mobile = useIsMobile()
  const messages = chat.data?.messages ?? []
  const add = (m: ChatMessage, i: number, text: string) => {
    const sg = m.suggestions?.[i]
    if (!sg) return
    addSuggestion.mutate({
      selector: sg.selector ?? '', rx: 0.5, ry: 0.5, text, source: 'chat', screen: sg.screen, state: sg.state, viewport: mobile ? '360' : 'desktop',
      from_suggestion: { message: m.id, index: i },
    }, { onSuccess: () => toast.success('Added to the changes list') })
  }
  return (
    <ChatDock badges={contextBadges({ step, screen, state })} messageCount={messages.length} className="rounded-xl border bg-card p-2.5">
      <ChatPanel
        className="border-0 p-0 [&_[role=log]]:max-h-[35dvh]"
        messages={messages} loading={has && chat.isPending} error={chat.isError ? (chat.error instanceof Error ? chat.error.message : 'Could not load the chat') : null}
        editable={has && !busy && !needsPick} sending={send.isPending} paused={chat.data?.paused ?? false}
        blocked={needsPick ? 'pickFirst' : has ? undefined : 'noVersion'} prompts={promptsFor(step)}
        bringChoices={bring} onSend={(text, done, from) => send.mutate({ text, ...(from ? { bring_from: { option: from } } : {}) }, { onSuccess: done })}
        onAddSuggestion={add} addingSuggestion={addSuggestion.isPending}
      />
    </ChatDock>
  )
}

export default function DesignStudioPage() {
  const { issue = '' } = useParams()
  const number = Number(issue)
  const repo = useRepoId()
  const navigate = useNavigate()
  const valid = Number.isInteger(number) && number > 0
  const qc = useQueryClient()
  const design = useDesign(number, valid)
  const [raising, setRaising] = useState(false)
  const [closing, setClosing] = useState(false)
  const [tourOpen, setTourOpen] = useState(false)
  const [tourNew, setTourNew] = useState(() => !tourSeen())
  const endTour = useCallback((how: 'done' | 'skipped') => {
    setTourOpen(false)
    setTourNew(false)
    markTourSeen(how)
    if (how === 'skipped') toast(TOUR_SKIPPED_TOAST)
  }, [])
  // finishing ends the run, so the page stops being "parked": the dialog with its result (the docs PR, the tickets) stays up
  const [finishing, setFinishing] = useState(false)
  const brief = useBrief(number, valid && design.data?.status === 'waiting')
  const plan = useOptionsPlan(number, valid && design.data?.status === 'waiting')
  // a build or an Apply that ends writes the designer's answers into the brief (#1501): load the brief and the gate again
  const doneKey = (design.data?.jobs ?? []).filter((j) => j.status !== 'running').map((j) => j.id).join(',')
    + '|' + (design.data?.options ?? []).map((o) => `${o.id}:${o.versions.join('.')}`).join(',')
  const seenKey = useRef<string | null>(null)
  useEffect(() => {
    if (!design.data) return
    const before = seenKey.current
    seenKey.current = doneKey
    if (before === null || before === doneKey) return
    void qc.invalidateQueries({ queryKey: qk.brief(repo, number) })
    void qc.invalidateQueries({ queryKey: ['repo', repo, 'design', number, 'option'] })
  }, [doneKey, design.data, qc, repo, number])
  usePageTitle(valid ? [`#${number} design`, design.data?.stage ?? null] : ['Not found'])
  const s = design.data
  const parked = s?.status === 'waiting'
  // Finish works on the picked option (with several options in the round), else on the only one that has a version
  const builtIds = (s?.options ?? []).filter((o) => o.versions.length > 0).map((o) => o.id)
  const picked = plan.data?.picked ?? null
  const gateOption = picked && builtIds.includes(picked) ? picked : builtIds.length === 1 ? builtIds[0] : null
  const planned = plan.data?.rounds.flatMap((r) => r.options).find((o) => o.id === gateOption)
  const needsPick = builtIds.length > 1 && gateOption === null && !plan.isPending
  const noUi = brief.data?.has_ui === false
  const planNow = plan.data ?? planFromState(s?.options ?? [])
  const roundOptions = activeOptions(planNow)
  const pick = usePickOption(number)
  // the shell: what the step bar and the checklist show comes from the queries the panels already use (same keys: no extra requests)
  const [params] = useSearchParams()
  const { hash } = useLocation()
  const latest = s?.options.find((o) => o.id === gateOption)?.versions.at(-1) ?? ''
  const shell = parked && gateOption !== null
  const shellOn = parked && !noUi
  const screensQ = useScreens(number, gateOption ?? '', shell)
  const gateQ = useFinishGate(number, gateOption ?? '', shell)
  const pinsQ = usePins(number, gateOption ?? '', latest, shell && latest !== '')
  const screens = screensQ.data?.screens ?? []
  // questions that wait for the owner: open ones, a dialog or window left to the coder, and the designer's gaps once built (#1501)
  const ownerQuestions = needsOwner(brief.data?.markdown ?? '', brief.data?.surface_questions ?? [], gateOption !== null, !noUi)
  const input: StudioInput = {
    briefApproved: brief.data?.approved === true,
    openQuestions: ownerQuestions,
    planned: (plan.data?.rounds.length ?? 0) > 0 || builtIds.length > 0,
    built: builtIds.length,
    failed: roundOptions.filter((o) => optionJobState(s?.jobs ?? [], o.id) === 'failed').length,
    hasOption: gateOption !== null,
    archived: gateOption !== null && !roundOptions.some((o) => o.id === gateOption),
    needsPick,
    busy: s?.jobs.some((j) => j.status === 'running') ?? false,
    building: s?.jobs.some((j) => j.status === 'running' && j.kind === 'build') ?? false,
    screensDone: screens.filter((x) => x.status === 'approved' || x.status === 'not needed').length,
    screensTotal: screens.length,
    noShot: statesWithoutShot(screensQ.data, gateQ.data),
    openChanges: (pinsQ.data ?? []).filter((x) => x.status === 'proposed' || x.status === 'approved').length,
  }
  const steps = deriveSteps(input)
  const asked = params.get('step')
  const shown: StepId = shownStep(steps, asked)
  const lock = askedLock(steps, asked)
  // A "Fix ›" asks for a step, a section of it and maybe a filter. The nonce makes every ask new: the same link twice, or a
  // link to the step already shown, still scrolls and highlights (the URL does not have to change).
  const [focus, setFocus] = useState<{ target: FocusTarget; nonce: number } | null>(null)
  const nonce = useRef(0)
  const request = (target: FocusTarget) => setFocus({ target, nonce: ++nonce.current })
  const goTarget = (target: FocusTarget) => {
    const why = steps.find((x) => x.id === target.step)?.locked
    if (why) { // never a silent no-op: say why, and where to go instead
      toast(why)
      return
    }
    const next = new URLSearchParams(params)
    next.set('step', target.step)
    navigate({ search: `?${next.toString()}`, hash: '' })
    request(target)
  }
  const goStep = (id: StepId, anchor?: string) => goTarget({ step: id, anchor })
  const itemHref = (t: FocusTarget) => `?step=${t.step}${t.anchor ? `#${t.anchor}` : ''}`
  // a link with a #anchor (or a deep link): ask for that section
  useEffect(() => { if (hash) request({ step: shown, anchor: hash.slice(1) }) }, [hash]) // oxlint-disable-line react-hooks/exhaustive-deps
  // scroll the section into view once it has rendered (a deadline poll, not a sleep), then flash it
  useEffect(() => {
    const id = focus?.target.anchor
    if (!id) return
    let frame = 0
    let flash = 0
    const until = performance.now() + 3000
    const look = () => {
      const el = document.getElementById(id)
      if (el) {
        el.scrollIntoView?.({ block: 'start' })
        el.setAttribute('data-focus-flash', '')
        flash = window.setTimeout(() => el.removeAttribute('data-focus-flash'), 1400)
      } else if (performance.now() < until) {
        frame = window.requestAnimationFrame(look)
      }
    }
    frame = window.requestAnimationFrame(look)
    return () => { window.cancelAnimationFrame(frame); window.clearTimeout(flash) }
  }, [focus])
  const filterNonce = focus?.nonce ?? 0
  const cardFilter = focus?.target.step === 'approve' && (focus.target.filter === 'to-approve' || focus.target.filter === 'no-shot')
    ? { filter: focus.target.filter, nonce: filterNonce } : null
  const changesFilter = focus?.target.step === 'refine' && focus.target.filter === 'open' ? { status: 'open' as const, nonce: filterNonce } : null
  // Options and Build once directions exist: a card per option; Canvas keeps the rest
  const showCards = shellOn && roundOptions.length > 0 && (shown === 'options' || shown === 'build')
  if (!valid) return <NotFound />
  if (design.error instanceof HttpError && design.error.status === 404) return <NotFound />
  return (
    <div className="min-h-dvh bg-background">
      <SiteHeader />
      <main className="mx-auto w-full max-w-6xl space-y-4 px-4 py-5 max-md:pb-20 sm:px-6">
        <Breadcrumb>
          <BreadcrumbList>
            <BreadcrumbItem><BreadcrumbLink render={<Link to={repoPath(repo)} />}>Board</BreadcrumbLink></BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem><BreadcrumbPage>#{number} design</BreadcrumbPage></BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>

        <div className="flex flex-wrap items-center gap-3">
          <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-brand/12 text-brand"><PaletteIcon className="size-4.5" aria-hidden /></span>
          <div className="min-w-0 flex-1">
            <h1 className="truncate text-lg font-semibold" data-testid="design-title">Design studio · #{number}</h1>
            <p className="text-sm text-muted-foreground" data-testid="design-stage">
              {s ? (parked ? `Stage: ${s.stage}` : `Run ${s.status}`) : design.isError ? 'Could not load' : 'Loading…'}
            </p>
          </div>
          {parked && shellOn && <TourButton highlighted={tourNew} onClick={() => setTourOpen(true)} />}
          {parked && (
            <Button variant="outline" className="max-md:hidden" data-testid="close-design" onClick={() => setClosing(true)}>
              <XIcon /> Close design
            </Button>
          )}
          {parked && (
            <OverflowMenu
              label="Design actions"
              items={[
                { id: 'close-design', label: 'Close design', icon: <XIcon />, destructive: true, onSelect: () => setClosing(true) },
                ...(s ? [{ id: 'raise-budget', label: 'Raise budget', icon: <WalletIcon />, onSelect: () => setRaising(true) }] : []),
              ]}
            />
          )}
          {(parked || finishing) && !noUi && gateOption && (
            <FinishDesign
              number={number} option={gateOption} version={latest} open={finishing} setOpen={setFinishing} onDone={() => navigate(repoPath(repo))}
              screens={screensQ.data} pins={pinsQ.data ?? []} onGo={goTarget}
              state={{ briefApproved: input.briefApproved, openQuestions: input.openQuestions, busy: input.busy }}
            />
          )}
          {parked && !noUi && needsPick && (
            <div className="max-md:w-full">
              <Button className="max-md:h-11 max-md:w-full" data-testid="finish-design" disabled>
                <FlagIcon /> Finish design
              </Button>
              <p data-testid="finish-blockers" className="mt-1 text-xs text-muted-foreground md:max-w-64">Pick an option first.</p>
            </div>
          )}
          {(parked || finishing) && noUi && (
            <SplitIntoTickets number={number} approved={brief.data?.approved === true} unanswered={ownerQuestions} open={finishing} setOpen={setFinishing} onDone={() => navigate(repoPath(repo))} />
          )}
        </div>

        {s && <BudgetBar s={s} parked={parked} onRaise={() => setRaising(true)} />}

        {s && shellOn && (
          <StudioStepper steps={steps} shown={shown} next={nextAction(steps, input)} onSelect={goStep} onFinish={gateOption !== null ? () => setFinishing(true) : undefined} />
        )}

        <div className={shellOn ? 'grid items-start gap-4 md:grid-cols-[minmax(0,1fr)_19rem]' : 'space-y-4'}>
          <div className="min-w-0 space-y-4 max-md:order-2">
            {shellOn && <StepHeading step={shown} />}
            {shellOn && lock && (
              <div role="status" data-testid="step-locked" className="flex flex-wrap items-center gap-2 rounded-xl border border-status-warn/40 bg-status-warn/5 px-3.5 py-2.5 text-sm">
                <span className="min-w-0 flex-1"><strong className="font-medium">{STEPS.find((x) => x.id === lock.step)?.title} is not open yet.</strong> {lock.reason}</span>
                {lock.link && (
                  <Button variant="outline" size="sm" className="max-md:h-11" data-testid="step-locked-go" onClick={() => goTarget(lock.link as FocusTarget)}>
                    Go to {STEPS.find((x) => x.id === lock.link?.step)?.title}
                  </Button>
                )}
              </div>
            )}
            {parked && (!shellOn || shown === 'brief') && (
              <div className="grid items-start gap-4 lg:grid-cols-2">
                <BriefPanel number={number} title={s?.title ?? ''} body={s?.body ?? ''} />
                <OpenQuestions number={number} optionStands={gateOption !== null} />
              </div>
            )}
            {shellOn && shown === 'finish' && (
              <p data-testid="finish-guide" className="rounded-xl border border-dashed p-4 text-sm text-muted-foreground">
                Use <strong className="font-medium text-foreground">Finish design</strong> at any time. The popup lists what is still missing and fixes it right there.
              </p>
            )}
            {shellOn && shown === 'approve' && gateOption !== null && (
              <ApproveGrid
                number={number} option={gateOption} version={latest} editable={!input.busy} lockedReason={input.busy ? 'A job is running. Wait for it to finish.' : null}
                paused={s?.paused ?? false} label={`Option ${gateOption.toUpperCase()}`}
                onRefine={() => goStep('refine')} pins={pinsQ.data ?? []} filterRequest={cardFilter}
                onShow={(p) => goTarget({ step: 'refine', anchor: `change-${p.id}`, filter: 'open' })}
              />
            )}
            {!s && design.isError ? (
              <div role="alert" data-testid="design-error" className="flex flex-wrap items-center gap-3 rounded-xl border border-status-fail-text/30 p-4 text-sm text-status-fail-text">
                <CircleAlertIcon className="size-4 shrink-0" aria-hidden />
                <span className="min-w-0 flex-1">{design.error instanceof Error ? design.error.message : 'Could not load the design studio.'}</span>
                <Button variant="outline" size="sm" className="max-md:h-11" onClick={() => void design.refetch()}>Retry</Button>
              </div>
            ) : s && showCards ? (
              <OptionCards
                number={number} state={s} options={roundOptions} picked={roundOptions.some((o) => o.id === picked) ? picked : null}
                picking={pick.isPending} onPick={(id) => pick.mutate(id)} onRefine={() => goStep('refine')} briefChanged={plan.data?.brief_changed === true}
              />
            ) : s ? (!shellOn || (shown !== 'brief' && shown !== 'finish')) && (
              shellOn && shown === 'refine' && gateOption !== null && latest !== ''
                ? <RefineStep number={number} state={s} option={gateOption} name={planned?.name} direction={planned?.direction} versions={s.options.find((o) => o.id === gateOption)?.versions ?? []} onGo={goStep} statusRequest={changesFilter} />
                : <Canvas number={number} state={s} />
            )
              : <div className="min-h-[22rem] animate-pulse rounded-xl bg-muted/40" aria-busy="true" />}
          </div>
          {shellOn && s && (
            <div className="space-y-4 max-md:order-1 md:sticky md:top-20 md:max-h-[calc(100dvh-6rem)] md:overflow-y-auto">
              <FinishChecklist items={checklistItems(input)} hrefFor={itemHref} onGo={goTarget} />
              <StudioChat
                number={number} option={gateOption} version={latest} step={shown} screen={params.get('screen') ?? ''} state={params.get('state') ?? ''}
                busy={input.busy} needsPick={needsPick}
                bring={gateOption === null ? [] : bringChoices(plan.data ?? undefined, gateOption, new Set(builtIds))}
              />
            </div>
          )}
        </div>
      </main>
      <Tour open={tourOpen} onClose={endTour} />
      {s && <RaiseBudgetDialog open={raising} onOpenChange={setRaising} number={number} current={s.budget_usd} />}
      <CloseDesignDialog open={closing} onOpenChange={setClosing} number={number} onClosed={() => navigate(repoPath(repo))} />
    </div>
  )
}
