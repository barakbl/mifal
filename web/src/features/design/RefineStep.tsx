// The Refine step (#948): the demo with its inspector, the changes list (decide, apply), the job that runs, the automatic review and
// the versions. The same data and hooks as the overview canvas, laid out as one column in the order of the design.
import { useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import { CircleAlertIcon, FileUpIcon, MessageSquareIcon, SparklesIcon, MousePointerClickIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useIsMobile } from '@/hooks/use-mobile'
import { useDemoBridge } from './useDemoBridge'
import type { Pin, ReviewImport, StudioState } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { AssumptionsCard } from './AssumptionsCard'
import { OpenQuestions } from './OpenQuestions'
import { RaiseBudgetDialog } from './BudgetBar'
import { ChangesPanel } from './ChangesPanel'
import { ReopenApplyConfirm } from './ReopenApplyConfirm'
import { DemoCard } from './DemoCard'
import { FeedbackChat } from './FeedbackChat'
import {
  publishedOf, useAddPin, useAskDesignerFix, useApplyChanges, useBrief, useDecideFinding, useDecideFindings, useDemoLoads, useDesignOption, useImportReview, usePatchPin, usePins, usePublished, useRefineReviewChange, useReviewImports, useRestoreVersion,
  useReview, useScreens, useSendChat, useSetAutoReview, useShotOverride, useStartReview, useTakeShots, useUnpublish,
} from './hooks'
import { Failed, JobsList } from './JobParts'
import { InspectorBox } from './InspectorBox'
import { applyPreview, briefScreenStates, demoHash, focusSearch, screenNames, type PinClick, type ScreenState } from './pins'
import { optionLabel } from './options'
import { refineNext } from './refineNext'
import { PublishDialog } from './PublishDialog'
import { PublishStatus } from './PublishStatus'
import { ReviewCard } from './ReviewCard'
import type { StepId } from './studioSteps'
import { UnreachedBox } from './UnreachedBox'
import { useAnswerAssumption } from './useAssumptions'
import { APPLY_CAP_USD, latestVersion, nextVersion, sortVersions } from './versions'
import { VersionsCard } from './VersionsCard'
import { landedLine, Working } from './Working'
import { formatCost } from '@/lib/format-run'

const errorText = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

/** the largest review file the server takes */
const MAX_REVIEW_BYTES = 1_000_000

const DEMO_FIX_TEXT = (version: string) => `The demo of ${version} does not load: its page fails to open. Find the cause and fix it, so every screen opens again.`

export function RefineStep({ number, state, option, name = '', direction = '', versions, onGo, statusRequest = null }: {
  number: number; state: StudioState; option: string; versions: string[]; onGo: (step: StepId) => void
  /** show only this status in the changes list, again on each new nonce */
  statusRequest?: { status: 'open'; nonce: number } | null
  /** the option's name and its one sentence (from the options plan) */
  name?: string; direction?: string
}) {
  const parked = state.status === 'waiting'
  const repo = useRepoId()
  const phone = useIsMobile()
  const detail = useDesignOption(number, option, parked)
  const [picked, setPicked] = useState<string | null>(null)
  const [focused, setFocused] = useState<string | null>(null)
  const [inspect, setInspect] = useState(false)
  const [click, setClick] = useState<{ click: PinClick; rect: DOMRect | null } | null>(null)
  const [sel, setSel] = useState<ScreenState | null>(null)
  const [reload, setReload] = useState(0)
  const [raising, setRaising] = useState(false)
  const [askedReview, setAskedReview] = useState<string | null>(null)
  const [publishing, setPublishing] = useState(false)
  const [justLoaded, setLoaded] = useState<ReviewImport | null>(null)
  const [chatOpen, setChatOpen] = useState(false)
  const [refiningId, setRefiningId] = useState<string | null>(null)
  const picker = useRef<HTMLInputElement>(null)

  const latest = latestVersion(versions) ?? versions[0]
  const version = picked && versions.includes(picked) ? picked : latest
  const metas = detail.data?.versions ?? []
  const meta = metas.find((v) => v.id === version)
  const building = detail.data?.building ?? null
  const editable = parked && version === latest && !building
  const ordered = sortVersions(versions)
  const previous = ordered.length > 1 && version === latest ? ordered[ordered.length - 2] : null

  const pinsQ = usePins(number, option, version)
  const pins: Pin[] = useMemo(() => pinsQ.data ?? [], [pinsQ.data])
  const patchPin = usePatchPin(number, option, version)
  const addPin = useAddPin(number, option, version)
  const send = useSendChat(number, option, version)
  const askFix = useAskDesignerFix(number, option, latest)
  const apply = useApplyChanges(number, option)
  const answerAssumption = useAnswerAssumption(number, option)
  const restore = useRestoreVersion(number, option, setPicked)
  const briefQ = useBrief(number, parked)
  const screensQ = useScreens(number, option, parked)
  const shotOverride = useShotOverride(number, option, version)
  const takeShots = useTakeShots(number, option, version)
  const reviewQ = useReview(number, option, version, parked)
  const startReview = useStartReview(number, option, version)
  const setAuto = useSetAutoReview(number, option)
  const decide = useDecideFinding(number, option, version)
  const decideMany = useDecideFindings(number, option, version)
  const demo = useDemoLoads(number, option, version, parked)
  const publishedQ = usePublished(number)
  const unpublish = useUnpublish(number)
  const published = publishedQ.data?.published ?? []
  const shownPublish = publishedOf(published, option, version)
  const importReview = useImportReview(number, option, (imp) => { setLoaded(imp); setChatOpen(true) })
  const imports = useReviewImports(number, parked)
  // the one just loaded, else the newest earlier import of this option (so the chat reopens after a reload)
  const loaded = justLoaded && justLoaded.option === option ? justLoaded : ((imports.data ?? []).filter((i) => i.option === option).at(-1) ?? null)
  const refine = useRefineReviewChange(number, option, version, loaded?.id ?? '')

  const review = reviewQ.data?.review ?? null
  const reviewRunning = review?.status === 'running'
  const auto = reviewQ.data?.auto ?? true
  const reviewJobs = new Set((review?.reviewers ?? []).map((r) => r.job).filter(Boolean))
  const reviewCost = state.jobs.filter((j) => reviewJobs.has(j.id)).reduce((sum, j) => sum + j.cost_usd, 0)
  const approved = applyPreview(pins)
  const briefChanged = detail.data?.brief_changed ?? false
  const work = approved + (briefChanged && approved === 0 ? 1 : 0)
  const canApply = editable && (approved > 0 || briefChanged) && !state.paused
  const next = nextVersion(latest)
  const startApply = () => apply.mutate(version, { onSuccess: () => setPicked(null) })
  const failedApply = !building && detail.data?.failed?.kind === 'apply' ? detail.data.failed : null
  const screens = useMemo(() => briefScreenStates(briefQ.data?.markdown ?? ''), [briefQ.data?.markdown])
  const hash = sel ? demoHash(sel.screen, sel.state) : ''
  const findings = (reviewQ.data?.findings ?? []).filter((p) => (p.status === 'proposed' || p.status === 'approved') && p.severity !== 'nice_to_have').length

  const bridge = useDemoBridge({
    mode: inspect && editable, inspect: true, pins, focused,
    onClick: (c) => setClick({ click: c, rect: bridge.frameRef.current?.getBoundingClientRect() ?? null }),
  })
  const element = (c: PinClick) => ({ selector: c.selector, text: c.text ?? '', label: c.label, screen: sel?.screen ?? '', state: sel?.state ?? '', viewport: phone ? '360' as const : 'desktop' as const, theme: 'light' as const })

  const lineIn = refineNext({
    applying: building?.kind === 'apply', building: building !== null, review: reviewRunning ? 'running' : 'idle', jobFailed: failedApply !== null,
    budgetRanOut: state.paused, demoDown: demo.data === false, previous, latest, nextVersion: next, work,
    toDecide: pins.filter((p) => p.status === 'proposed').length,
    unverified: pins.filter((p) => p.status === 'applied' && p.unverified && p.applied_in === latest).length,
    checked: pins.filter((p) => p.status === 'applied' && !p.unverified && p.applied_in === latest).length,
    pins: pins.length, autoReview: auto, notNeeded: review?.status === 'done' && findings === 0, findings,
  })
  const hint = state.paused ? 'The run budget is used up. Raise it to go on.'
    : !editable ? (version === latest ? 'A job is running.' : `Only ${latest} can be changed. Restore ${version} to start from it.`)
    : !(approved > 0 || briefChanged) ? 'Approve changes on the list, then apply them together.'
    : `Makes ${next}. Up to ${formatCost(APPLY_CAP_USD)}${auto ? ' · review runs after' : ''}.`
  const waitingNext = building?.kind === 'apply' ? pins.filter((p) => p.status === 'approved' && Date.parse(p.created_at) > Date.parse(building.started_at)).length : 0
  const label = work > 0 ? `Apply ${work} ${work === 1 ? 'change' : 'changes'}` : 'Apply'
  const unreachedFix = (names: string[], onDone?: () => void) => askFix.mutate(names, { onSuccess: onDone })
  const onFile = async (file: File | undefined) => {
    if (!file) return
    if (file.size > MAX_REVIEW_BYTES) { toast.error('That file is too big', { description: 'A review file is at most 1 MB.' }); return }
    let data: unknown
    try { data = JSON.parse(await file.text()) } catch { toast.error('Could not read the review', { description: 'The file is not valid JSON.' }); return }
    importReview.mutate(data, { onError: (e) => toast.error('Could not load the review', { description: errorText(e, 'The file was refused') }) })
  }
  const full = repoPath(repo, `/design/${number}/view`) + focusSearch({ option, version })

  return (
    <div className="space-y-4" data-testid="design-canvas">
      <ReopenApplyConfirm ask={apply.ask} pending={apply.isPending} onConfirm={() => apply.confirmReopen({ onSuccess: () => setPicked(null) })} onCancel={apply.cancelReopen} />
      <header className="space-y-0.5">
        <p className="flex flex-wrap items-center gap-2 text-sm font-medium">
          <span data-testid="option-title">{optionLabel({ id: option, name })}</span>
          {meta && <span data-testid="version-cost" className="text-xs font-normal text-muted-foreground tabular-nums">{version} · {meta.kind === 'restore' ? 'free' : formatCost(meta.cost_usd)}</span>}
        </p>
        {direction && <p data-testid="option-direction" className="text-sm text-muted-foreground">{direction}</p>}
      </header>
      <div data-testid="refine-next" className="flex flex-wrap items-center gap-3 rounded-xl border border-brand/30 bg-brand/5 p-3.5">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold">{lineIn.title}</p>
          <p className="text-xs text-muted-foreground">{lineIn.hint}</p>
        </div>
        {lineIn.action === 'inspect' && editable && !inspect && (
          <Button size="sm" className="max-md:h-11" data-testid="next-inspect" onClick={() => setInspect(true)}><MousePointerClickIcon /> Inspect the demo</Button>
        )}
        {lineIn.action === 'approve' && <Button size="sm" className="max-md:h-11" data-testid="next-approve" onClick={() => onGo('approve')}>Approve screens</Button>}
      </div>

      {state.paused && (
        <section role="alert" data-testid="budget-ran-out" className="space-y-2 rounded-xl border border-status-fail-text/30 p-3.5">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-status-fail-text"><CircleAlertIcon className="size-4" aria-hidden /> The budget ran out</h2>
          <p className="text-sm">The run used its whole budget and the job stopped. Raise the budget, then Apply again: the edits already made are kept. Nothing was lost.</p>
          <Button size="sm" className="max-md:h-11" data-testid="refine-raise-budget" onClick={() => setRaising(true)}>Raise budget</Button>
        </section>
      )}
      {building && (
        <div className="space-y-1.5">
          <Working number={number} job={building} what={building.kind === 'apply' ? `Applying changes into ${building.version ?? 'the next version'}…` : 'Building…'} />
          <p data-testid="keep-working" className="text-xs text-muted-foreground">You can keep pinning and chatting: new changes go to the next round.</p>
        </div>
      )}
      {failedApply && <Failed job={failedApply} onRetry={startApply} retrying={apply.isPending} retryLabel="Retry" />}

      <DemoCard
        number={number} option={option} version={version} versions={versions} metas={metas} hash={`${hash}`} screens={screens} sel={sel}
        onSel={setSel} inspect={inspect && editable} canInspect={editable} onInspect={(on) => { setInspect(on); if (!on) setClick(null) }}
        loads={demo.data} fullHref={full} previous={previous} restoring={restore.isPending} asking={askFix.isPending} onPublish={() => setPublishing(true)}
        onReload={() => { setReload((n) => n + 1); void demo.refetch() }} onRestore={(v) => restore.mutate(v)}
        onAskFix={() => send.mutate({ text: DEMO_FIX_TEXT(version) }, { onSuccess: () => toast.success('Asked the designer', { description: 'Their answer shows in the chat of the full screen view.' }) })}
        onVersion={setPicked} frameRef={bridge.frameRef} onLoad={bridge.onLoad} key={reload}
      />
      {shownPublish && <div data-testid="refine-publish-status"><PublishStatus entry={shownPublish} label={version} /></div>}
      <UnreachedBox
        meta={meta} editable={editable} busy={shotOverride.isPending} asking={askFix.isPending}
        onOverride={(screen, st, reason) => shotOverride.mutate({ body: { screen, state: st, reason } })} onAskDesigner={(names) => unreachedFix(names)} lockedWhy={editable ? null : hint}
      />
      {meta?.kind === 'apply' && (() => {
        const job = state.jobs.find((j) => j.kind === 'apply' && j.option === option && j.version === version)
        const line = job ? landedLine(job, pins) : null
        return line ? <p className="text-xs font-medium" data-testid="version-landed">{line}</p> : null
      })()}
      {meta?.summary && meta.kind === 'apply' && <p className="text-xs text-muted-foreground" data-testid="version-summary">{meta.summary}</p>}

      <OpenQuestions number={number} optionStands={option !== ''} filter="refine" id="refine-questions" />
      <AssumptionsCard
        items={detail.data?.assumptions ?? []} editable={editable} busy={answerAssumption.isPending}
        onAnswer={(id, body) => answerAssumption.mutateAsync({ id, body })}
      />
      {parked && (
        <div className="flex flex-wrap items-center gap-2" data-testid="review-load">
          <input
            ref={picker} type="file" accept=".json,application/json" className="hidden" data-testid="review-file" aria-label="Review file"
            onChange={(e) => { void onFile(e.target.files?.[0]); e.target.value = '' }}
          />
          <Button variant="outline" size="sm" className="max-md:h-11" data-testid="load-review" disabled={!editable || importReview.isPending} onClick={() => picker.current?.click()}>
            <FileUpIcon /> {importReview.isPending ? 'Reading the review…' : 'Load review'}
          </Button>
          {loaded && !chatOpen && (
            <Button variant="ghost" size="sm" className="max-md:h-11" data-testid="open-review-chat" onClick={() => setChatOpen(true)}>
              <MessageSquareIcon /> Tester review
            </Button>
          )}
          <p className="min-w-0 flex-1 text-xs text-muted-foreground">A tester's file from a published demo: the agent proposes changes to approve, decline or refine.</p>
        </div>
      )}
      <div id="changes-list">
        <ChangesPanel
          statusRequest={statusRequest}
          pins={pins} loading={pinsQ.isPending} error={pinsQ.isError ? errorText(pinsQ.error, 'Could not load the changes') : null}
          editable={editable} draft={null} saving={false} focused={focused} deciding={decide.isPending || decideMany.isPending}
          job={building?.kind === 'apply' ? { startedAt: building.started_at } : null}
          onFocus={setFocused}
          onJump={(p) => { setSel({ screen: p.screen ?? '', state: p.state ?? '' }); setFocused(p.id) }}
          onSaveDraft={() => undefined} onCancelDraft={() => undefined}
          onHold={(p, status) => patchPin.mutate({ id: p.id, body: { status } })}
          screenChoices={screenNames(screens)} onChooseScreen={(p, screen) => patchPin.mutate({ id: p.id, body: { screen } })}
          onDecide={(p, action, reason) => decide.mutate({ id: p.id, body: { action, ...(reason ? { reason } : {}) } })}
          onBulk={(body) => decideMany.mutate(body)}
          empty={(
            <div data-testid="pins-empty" className="space-y-1 rounded-lg border border-dashed p-4 text-center">
              <p className="text-sm font-medium">No changes yet</p>
              <p className="text-xs text-muted-foreground">Pin a comment on the demo with Inspect, ask the designer in the full screen view, or edit the brief. Apply turns them into a new version.</p>
            </div>
          )}
          foot={parked && (
            <div className="flex flex-wrap items-center gap-2 border-t pt-3">
              <p data-testid="apply-hint" className="min-w-0 flex-1 text-xs text-muted-foreground">
                {waitingNext > 0 ? `${waitingNext} ${waitingNext === 1 ? 'change waits' : 'changes wait'} for the next round. ` : ''}{hint}
              </p>
              <Button className="max-md:h-11 max-md:w-full" data-testid="apply-changes" disabled={!canApply || apply.isPending} onClick={startApply}>
                <SparklesIcon /> {label}
              </Button>
            </div>
          )}
        />
      </div>

      <div className="grid items-start gap-4 md:grid-cols-2">
        <ReviewCard
          state={reviewQ.data} loading={reviewQ.isPending} error={reviewQ.isError ? errorText(reviewQ.error, 'Could not load the review') : null}
          version={version} nextVersion={next} editable={editable} paused={state.paused} starting={startReview.isPending} toggling={setAuto.isPending}
          waiting={approved} cost={reviewCost} screens={screensQ.data?.screens ?? []}
          onToggle={(on) => setAuto.mutate(on)} onReview={() => startReview.mutate()} onApprove={() => onGo('approve')}
          retaking={takeShots.isPending} asking={askFix.isPending} asked={askedReview !== null && askedReview === (review?.id ?? null)} overriding={shotOverride.isPending}
          onRetake={() => takeShots.mutate()}
          onAskDesigner={(names) => unreachedFix(names, () => setAskedReview(review?.id ?? null))}
          onOverride={(screen, st, reason) => shotOverride.mutate(reason === null ? { body: { screen, state: st }, clear: true } : { body: { screen, state: st, reason } })}
        />
        <VersionsCard
          number={number} option={option} versions={versions} metas={metas} editable={parked && !building} restoring={restore.isPending}
          onRestore={(v) => restore.mutate(v)}
          published={published} unpublishing={unpublish.isPending} onUnpublish={(v) => unpublish.mutate({ option, version: v })}
        />
      </div>
      <JobsList jobs={state.jobs} />
      {click && (
        <InspectorBox
          click={click.click} frame={click.rect} docked={phone} busy={addPin.isPending || send.isPending} canRequest={editable}
          onAsk={(text) => send.mutate({ text, element: element(click.click) }, {
            onSuccess: () => { setClick(null); toast.success('Asked the designer', { description: 'Their answer shows in the chat of the full screen view.' }) },
          })}
          onRequest={(text) => addPin.mutate({
            selector: click.click.selector, rx: click.click.rx, ry: click.click.ry, text, screen: sel?.screen, state: sel?.state, viewport: phone ? '360' : 'desktop',
          }, { onSuccess: (pin) => { setClick(null); setFocused(pin.id); toast.success('Added to the changes list') } })}
          onClose={() => setClick(null)}
        />
      )}
      <PublishDialog open={publishing} onOpenChange={setPublishing} number={number} option={option} version={version} />
      {loaded && chatOpen && (
        <FeedbackChat
          imp={loaded} pins={pins} editable={editable} busy={decide.isPending || refine.isPending} refiningId={refiningId}
          onApprove={(p) => decide.mutate({ id: p.id, body: { action: 'approve' } })}
          onDecline={async (p, reason) => { await decide.mutateAsync({ id: p.id, body: { action: 'reject', reason } }) }}
          onRefine={async (p, text) => { setRefiningId(p.id); try { await refine.mutateAsync({ pin: p.id, text }) } finally { setRefiningId(null) } }}
          onShow={(p) => { setSel({ screen: p.screen ?? '', state: p.state ?? '' }); setFocused(p.id); setChatOpen(false) }}
          onClose={() => setChatOpen(false)}
        />
      )}
      <RaiseBudgetDialog open={raising} onOpenChange={setRaising} number={number} current={state.budget_usd} />
    </div>
  )
}
