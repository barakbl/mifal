// The canvas of the design studio: build option A from the approved brief, the demo in its sandboxed frame with comment
// pins, a side chat, the changes list ("Apply changes" sends the approved ones → the next version), versions and compare.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { toast } from 'sonner'
import {
  CameraIcon, CircleAlertIcon, GitCompareIcon, Loader2Icon, MapPinIcon, MonitorIcon, PaletteIcon,
  RotateCcwIcon, SparklesIcon, CheckCircle2Icon, Columns2Icon,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Toggle } from '@/components/ui/toggle'
import { OverflowMenu } from './OverflowMenu'
import { rovingTabs } from './roving'
import type { Pin, PlannedOption, StudioJob, StudioState } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { ChatPanel } from './ChatPanel'
import { CompareView } from './CompareView'
import { DemoFrame } from './DemoFrame'
import {
  useAddPin, useApplyChanges, useBuildOption, useDecideFinding, useDecideFindings, useDesignChat, useDesignOption, usePatchPin,
  usePins, useRestoreVersion, useReview, useSendChat, useShots, useScreenApproval, useScreens, useShotOverride, useStartReview, useTakeShots, useOptionsPlan,
  usePickOption,
} from './hooks'
import { activeOptions, bringChoices, earlierOptions, failedJob, optionJobState, optionLabel, planFromState } from './options'
import { OptionsSetup } from './OptionsSetup'
import { ChangesPanel } from './ChangesPanel'
import { ReviewStatus } from './ReviewStatus'
import { ScreensList } from './ScreensList'
import { ShotsGallery } from './ShotsGallery'
import { SideBySide } from './SideBySide'
import { applyLabel, applyPreview, demoHash, framePins, isFromFrame, parsePinMessage, type PinClick } from './pins'
import { APPLY_CAP_USD, compareDefault, latestVersion, versionLabel } from './versions'

type View = 'demo' | 'shots'

const errorText = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

function EmptyCard({ children }: { children: React.ReactNode }) {
  return (
    <div data-testid="design-canvas-empty" className="grid min-h-[22rem] place-items-center rounded-xl border border-dashed bg-muted/30 p-6 text-center">
      <div className="max-w-sm space-y-2">
        <PaletteIcon className="mx-auto size-6 text-muted-foreground" aria-hidden />
        {children}
      </div>
    </div>
  )
}

/** A running build / apply job: what it is, its cap and a spinner. The page polls until it ends. */
function Working({ job, what }: { job: StudioJob; what: string }) {
  return (
    <div role="status" data-testid="design-working" className="flex items-center gap-2.5 rounded-xl border bg-card p-3 text-sm">
      <Loader2Icon className="size-4 shrink-0 animate-spin text-brand" aria-hidden />
      <span className="min-w-0 flex-1">{what} <span className="break-words text-muted-foreground">(job {job.id}, up to {formatCost(job.cap_usd)}; {formatCost(job.cost_usd)} so far)</span></span>
    </div>
  )
}

function Failed({ job, onRetry, retrying, retryLabel }: { job: StudioJob; onRetry: () => void; retrying: boolean; retryLabel: string }) {
  return (
    <div role="alert" data-testid="design-job-failed" className="flex flex-wrap items-center gap-3 rounded-xl border border-status-fail-text/30 p-3 text-sm text-status-fail-text">
      <CircleAlertIcon className="size-4 shrink-0" aria-hidden />
      <span className="min-w-0 flex-1">Job {job.id} ({job.kind}) failed{job.error ? `: ${job.error}` : ''}. It cost {formatCost(job.cost_usd)}.</span>
      <Button variant="outline" size="sm" className="max-md:h-11" disabled={retrying} onClick={onRetry} data-testid="design-job-retry">{retryLabel}</Button>
    </div>
  )
}

/** An option of the active round that has no demo yet: it is building, it failed (retry), or nothing ran. */
function OptionPending({ number, state, option, parked }: { number: number; state: StudioState; option: PlannedOption; parked: boolean }) {
  const build = useBuildOption(number, option.id)
  const running = state.jobs.find((j) => j.option === option.id && j.kind === 'build' && j.status === 'running')
  const failed = failedJob(state.jobs, option.id)
  if (running) return <Working job={running} what={`Building ${optionLabel(option)} from the brief…`} />
  return (
    <div className="space-y-3">
      {failed && <Failed job={failed} onRetry={() => build.mutate()} retrying={build.isPending} retryLabel="Retry build" />}
      {!failed && (
        <EmptyCard>
          <p className="text-sm font-medium">{optionLabel(option)} has no demo yet</p>
          {parked && !state.paused && (
            <Button className="max-md:h-11" data-testid="build-option" disabled={build.isPending} onClick={() => build.mutate()}>
              Build {optionLabel(option)}
            </Button>
          )}
          {parked && state.paused && (
            <p data-testid="build-paused" className="text-sm text-status-fail-text">The run budget is used up, so nothing can be built. Raise it to go on.</p>
          )}
        </EmptyCard>
      )}
    </div>
  )
}

function JobsList({ jobs }: { jobs: StudioJob[] }) {
  const mine = jobs.filter((j) => j.option)
  if (mine.length === 0) return null
  return (
    <details data-testid="design-jobs" className="rounded-xl border bg-card p-3 text-sm">
      <summary className="cursor-pointer font-medium max-md:py-2">Jobs and costs ({mine.length})</summary>
      <ul className="mt-2 space-y-1">
        {mine.map((j) => (
          <li key={j.id} data-testid={`job-${j.id}`} className="flex flex-wrap items-center gap-x-3 text-xs">
            <span className="font-mono">{j.id}</span>
            <span>{j.kind}{j.version ? ` → ${j.version}` : ''}</span>
            <span className={j.status === 'failed' ? 'text-status-fail-text' : 'text-muted-foreground'}>{j.status}</span>
            <span className="ml-auto tabular-nums">{j.status === 'running' ? `up to ${formatCost(j.cap_usd)}` : formatCost(j.cost_usd)}</span>
          </li>
        ))}
      </ul>
    </details>
  )
}

type OptionInfo = { name: string; direction: string; picked: boolean; archived: boolean; multi: boolean }

function OptionView({ number, state, option, parked, versions, info, bring = [], picking = false, onPick }: {
  number: number; state: StudioState; option: string; parked: boolean; versions: string[]
  info?: OptionInfo; bring?: { id: string; label: string }[]; picking?: boolean; onPick?: () => void
}) {
  const detail = useDesignOption(number, option, parked)
  const [picked, setPicked] = useState<string | null>(null)
  const [pinMode, setPinMode] = useState(false)
  // a draft or a focused pin belongs to the version it was made on: another version starts clean
  const [draftOn, setDraftOn] = useState<{ version: string; click: PinClick } | null>(null)
  const [focusOn, setFocusOn] = useState<{ version: string; id: string } | null>(null)
  const [pair, setPair] = useState<[string, string] | null>(null)
  const [loaded, setLoaded] = useState(0)
  const [view, setView] = useState<View>('demo')
  const [askedReview, setAskedReview] = useState<string | null>(null)
  // the screen and state the demo shows: an item of the changes list jumps it there (`#screen=…&state=…`)
  const [hash, setHash] = useState('')
  const frameRef = useRef<HTMLIFrameElement>(null)

  const latest = latestVersion(versions) ?? versions[0]
  const version = picked && versions.includes(picked) ? picked : latest
  const meta = detail.data?.versions.find((v) => v.id === version)
  const building = detail.data?.building ?? null
  const needsPick = !!info && info.multi && !info.picked && !info.archived
  const blockedWhy = info?.archived ? 'archived' as const : needsPick ? 'needsPick' as const : undefined
  const editable = parked && version === latest && !building && !info?.archived && !needsPick

  const pinsQ = usePins(number, option, version)
  const chatQ = useDesignChat(number, option, version)
  const pins: Pin[] = useMemo(() => pinsQ.data ?? [], [pinsQ.data])
  const draft = draftOn?.version === version ? draftOn.click : null
  const focused = focusOn?.version === version ? focusOn.id : null
  const setDraft = (click: PinClick | null) => setDraftOn(click ? { version, click } : null)
  const addPin = useAddPin(number, option, version)
  const patchPin = usePatchPin(number, option, version)
  const send = useSendChat(number, option, version)
  const apply = useApplyChanges(number, option)
  const restore = useRestoreVersion(number, option, setPicked)
  const shotsQ = useShots(number, option, version, view === 'shots')
  const takeShots = useTakeShots(number, option, version)
  const shotOverride = useShotOverride(number, option, version)
  const screensQ = useScreens(number, option, parked)
  const approval = useScreenApproval(number, option)
  const reviewQ = useReview(number, option, version, parked)
  const startReview = useStartReview(number, option, version)
  const decide = useDecideFinding(number, option, version)
  const decideMany = useDecideFindings(number, option, version)
  const reviewRunning = reviewQ.data?.review?.status === 'running'
  const reviewJobs = new Set((reviewQ.data?.review?.reviewers ?? []).map((r) => r.job).filter(Boolean))
  const reviewCost = state.jobs.filter((j) => reviewJobs.has(j.id)).reduce((sum, j) => sum + j.cost_usd, 0)

  const approved = applyPreview(pins)
  const briefChanged = detail.data?.brief_changed ?? false
  const hasWork = approved > 0 || briefChanged
  const canApply = editable && hasWork && !state.paused && !apply.isPending

  const post = useCallback((msg: Record<string, unknown>) => {
    frameRef.current?.contentWindow?.postMessage({ source: 'mifal-studio', ...msg }, '*')
  }, [])
  useEffect(() => { post({ type: 'mode', on: pinMode && editable }) }, [post, pinMode, editable, loaded])
  useEffect(() => { post({ type: 'pins', pins: framePins(pins) }) }, [post, pins, loaded])
  useEffect(() => { post({ type: 'focus', id: focused }) }, [post, focused])
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (!isFromFrame(e.source, frameRef.current)) return
      const d = e.data as { source?: unknown; type?: unknown } | null
      if (d && d.source === 'mifal-pin' && d.type === 'ready') { setLoaded((n) => n + 1); return }
      const click = parsePinMessage(e.data)
      if (click && pinMode && editable) setDraftOn({ version, click })
    }
    window.addEventListener('message', onMessage)
    return () => window.removeEventListener('message', onMessage)
  }, [pinMode, editable, version])

  const startApply = () => apply.mutate(version, { onSuccess: () => { setPicked(null); setDraft(null) } })
  const viewTabs = rovingTabs(['demo', 'shots'], view, (id) => setView(id as View))
  const comparing = pair !== null
  const toggleCompare = () => setPair((p) => (p ? null : compareDefault(versions)))

  return (
    <div className="space-y-3" data-testid="design-canvas">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium" data-testid="option-title">{optionLabel({ id: option, name: info?.name ?? '' })}</span>
        {info?.picked && info.multi && (
          <span data-testid="picked-badge" className="inline-flex items-center gap-1 rounded-full bg-brand/12 px-2 py-0.5 text-xs font-medium text-brand">
            <CheckCircle2Icon className="size-3.5" aria-hidden /> Picked
          </span>
        )}
        {info?.archived && <span data-testid="archived-badge" className="rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">Earlier round</span>}
        <select
          aria-label="Version" data-testid="version-select" value={version} onChange={(e) => setPicked(e.target.value)}
          className="h-8 max-w-full rounded-lg border bg-background px-2 text-sm max-md:h-11"
        >
          {versions.map((v) => {
            const m = detail.data?.versions.find((x) => x.id === v)
            return <option key={v} value={v}>{m ? versionLabel(m) : v}</option>
          })}
        </select>
        {meta && (
          <span data-testid="version-cost" className="text-xs text-muted-foreground tabular-nums">
            {meta.kind === 'restore' ? 'free' : formatCost(meta.cost_usd)}
          </span>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {parked && version !== latest && !building && (
            <Button variant="outline" size="sm" className="max-md:hidden" data-testid="restore-version" disabled={restore.isPending} onClick={() => restore.mutate(version)}>
              <RotateCcwIcon /> Restore {version} as a new version
            </Button>
          )}
          <OverflowMenu
            testId="option-more-actions"
            items={parked && version !== latest && !building
              ? [{ id: 'restore-version', label: `Restore ${version} as a new version`, icon: <RotateCcwIcon />, disabled: restore.isPending, onSelect: () => restore.mutate(version) }]
              : []}
          />
          {versions.length > 1 && (
            <Button
              variant={comparing ? 'secondary' : 'outline'} size="sm" className="hidden md:inline-flex" aria-pressed={comparing}
              data-testid="compare-toggle" onClick={toggleCompare}
            >
              <GitCompareIcon /> Compare
            </Button>
          )}
          {needsPick && onPick && (
            <Button size="sm" className="max-md:h-11" data-testid={`pick-${option}`} disabled={picking} onClick={onPick}>
              <CheckCircle2Icon /> Pick this option
            </Button>
          )}
          {editable && (
            <Toggle
              pressed={pinMode} onPressedChange={setPinMode} variant="outline" size="sm" className="max-md:h-11" data-testid="pin-mode"
              aria-label="Request change"
            >
              <MapPinIcon /> Request change
            </Toggle>
          )}
        </div>
      </div>

      {versions.length > 1 && (
        <p data-testid="no-compare-note" className="text-xs text-muted-foreground md:hidden">
          Comparing versions side by side needs a wider screen. Use the version menu to switch.
        </p>
      )}
      {info?.direction && <p data-testid="option-direction" className="text-sm text-muted-foreground">{info.direction}</p>}
      {building && <Working job={building} what={building.kind === 'apply' ? `Applying changes into ${building.version ?? 'the next version'}…` : 'Building…'} />}
      {!building && detail.data?.failed && detail.data.failed.kind === 'apply' && (
        <Failed job={detail.data.failed} onRetry={startApply} retrying={apply.isPending} retryLabel="Try again" />
      )}
      {meta && meta.warnings.length > 0 && (
        <div data-testid="version-warnings" className="rounded-xl border border-status-warn/40 bg-status-warn/5 p-3 text-sm">
          <p className="font-medium">Not everything in the brief is marked in this demo</p>
          <ul className="mt-1 list-disc pl-5 text-xs text-muted-foreground">{meta.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        </div>
      )}
      {meta?.summary && meta.kind === 'apply' && <p className="text-xs text-muted-foreground" data-testid="version-summary">{meta.summary}</p>}

      {comparing && pair ? (
        <CompareView number={number} option={option} versions={versions} left={pair[0]} right={pair[1]} onChange={(l, r) => setPair([l, r])} />
      ) : null}

      <div className={comparing ? 'grid gap-4 md:hidden lg:grid-cols-[minmax(0,1fr)_22rem]' : 'grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]'}>
        <div className="min-w-0 space-y-2">
          <div role="tablist" aria-label="Demo views" className="flex flex-wrap items-center gap-1.5" onKeyDown={viewTabs.onKeyDown}>
            {([
              ['demo', 'Demo', <MonitorIcon key="i" />], ['shots', 'Screenshots', <CameraIcon key="i" />],
            ] as const).map(([id, label, icon]) => (
              <Button
                key={id} role="tab" size="sm" variant={view === id ? 'secondary' : 'ghost'} aria-selected={view === id}
                data-testid={`view-${id}`} className="max-md:h-11" tabIndex={viewTabs.tabIndex(id)} onClick={() => setView(id)}
              >
                {icon} {label}
              </Button>
            ))}
          </div>
          {view === 'shots' && (
            <ShotsGallery
              number={number} option={option} version={version} state={shotsQ.data} loading={shotsQ.isPending}
              canTake={parked && !reviewRunning} taking={takeShots.isPending} onTake={() => takeShots.mutate()}
            />
          )}
          <div className={`overflow-hidden rounded-xl border ${pinMode && editable ? 'ring-2 ring-brand/50' : ''} ${view === 'demo' ? '' : 'hidden'}`}>
            <DemoFrame
              number={number} option={option} version={version} hash={hash} className="h-[60dvh]" frameRef={frameRef}
              onLoad={() => setLoaded((n) => n + 1)}
            />
          </div>
          {view === 'demo' && pinMode && editable && <p className="text-xs text-muted-foreground" data-testid="pin-mode-hint">Click a spot in the demo to drop a pin.</p>}
        </div>
        <div className="space-y-3">
          <div className="space-y-1.5 rounded-xl border bg-card p-3.5">
            <Button
              className="w-full max-md:h-11" data-testid="apply-changes" disabled={!canApply} onClick={startApply}
            >
              <SparklesIcon /> {applyLabel(approved, briefChanged)}
            </Button>
            <p className="text-xs text-muted-foreground" data-testid="apply-hint">
              {state.paused ? 'The run budget is used up. Raise it to go on.'
                : info?.archived ? 'This option is from an earlier round: you can view it, not change it.'
                : needsPick ? 'Pick this option to change it.'
                : !editable ? (version === latest ? 'A job is running.' : `Only ${latest} can be changed. Restore ${version} to start from it.`)
                : !hasWork ? 'Approve changes on the list below, then apply them together.'
                : `Writes ${briefChanged && !approved ? 'the brief edit' : 'the approved changes'} into a new version. Up to ${formatCost(APPLY_CAP_USD)}.`}
            </p>
          </div>
          <ChangesPanel
            pins={pins} loading={pinsQ.isPending} error={pinsQ.isError ? errorText(pinsQ.error, 'Could not load the changes') : null}
            editable={editable} draft={draft} saving={addPin.isPending} focused={focused} deciding={decide.isPending || decideMany.isPending}
            onFocus={(id) => setFocusOn({ version, id })}
            onJump={(p) => { setView('demo'); setHash(demoHash(p.screen, p.state)); setFocusOn({ version, id: p.id }) }}
            bringChoices={bring} blocked={blockedWhy}
            onSaveDraft={(text, from) => draft && addPin.mutate({ selector: draft.selector, rx: draft.rx, ry: draft.ry, text, ...(from ? { bring_from: { option: from } } : {}) }, { onSuccess: () => setDraft(null) })}
            onCancelDraft={() => setDraft(null)}
            onHold={(p, status) => patchPin.mutate({ id: p.id, body: { status } })}
            onDecide={(p, action, reason) => decide.mutate({ id: p.id, body: { action, ...(reason ? { reason } : {}) } })}
            onBulk={(body) => decideMany.mutate(body)}
          >
            <ScreensList
              number={number} option={option} version={latest} state={screensQ.data} loading={screensQ.isPending}
              editable={editable && !reviewRunning} busy={approval.isPending || shotOverride.isPending}
              onApprove={(screen) => approval.mutate({ screen })} onReopen={(screen) => approval.mutate({ screen, reopen: true })}
              onOverride={(screen, state, reason) => shotOverride.mutate(
                reason === null ? { body: { screen, state }, clear: true } : { body: { screen, state, reason } },
              )}
            />
            <ReviewStatus
              state={reviewQ.data} loading={reviewQ.isPending} error={reviewQ.isError ? errorText(reviewQ.error, 'Could not load the review') : null}
              editable={editable} paused={state.paused} starting={startReview.isPending} cost={reviewCost}
              onReview={() => startReview.mutate()}
              retaking={takeShots.isPending} onRetake={() => takeShots.mutate()}
              overriding={shotOverride.isPending}
              onOverride={(screen, state, reason) => shotOverride.mutate(
                reason === null ? { body: { screen, state }, clear: true } : { body: { screen, state, reason } },
              )}
              asking={send.isPending} asked={askedReview !== null && askedReview === (reviewQ.data?.review?.id ?? null)}
              onAskDesigner={(names) => send.mutate({ text: askDesignerText(names) }, {
                onSuccess: () => {
                  setAskedReview(reviewQ.data?.review?.id ?? null)
                  toast.success('Asked the designer', { description: 'Their answer shows in the chat.' })
                },
              })}
            />
          </ChangesPanel>
          <ChatPanel
            messages={chatQ.data?.messages ?? []} loading={chatQ.isPending}
            error={chatQ.isError ? errorText(chatQ.error, 'Could not load the chat') : null}
            editable={editable} sending={send.isPending} paused={chatQ.data?.paused ?? false}
            bringChoices={bring} blocked={blockedWhy}
            onSend={(text, done, from) => send.mutate({ text, ...(from ? { bring_from: { option: from } } : {}) }, { onSuccess: done })}
          />
        </div>
      </div>
      <JobsList jobs={state.jobs} />
    </div>
  )
}

/** The chat message that asks the designer to make every screen and state open from its link (the build defect). */
function askDesignerText(unreached: string[]): string {
  const which = unreached.length > 0 ? ` Not reached now: ${unreached.join(', ')}.` : ''
  return `Make every screen and state of the brief open from the URL hash, as #screen=<slug>&state=<slug> (slugs are the lower-case, dash-separated names in the brief), and keep the state switcher marked data-mifal-scaffold.${which}`
}

export function Canvas({ number, state }: { number: number; state: StudioState }) {
  const parked = state.status === 'waiting'
  const busy = state.jobs.some((j) => j.status === 'running' && j.option)
  const planQ = useOptionsPlan(number, parked || state.options.length > 0, busy)
  const pick = usePickOption(number)
  const [sel, setSel] = useState<string | null>(null)
  const [side, setSide] = useState(false)
  const [rebuilding, setRebuilding] = useState(false)

  const plan = planQ.data ?? planFromState(state.options)
  if (!plan || plan.rounds.length === 0) {
    if (planQ.isPending && parked) return <div className="h-40 animate-pulse rounded-xl bg-muted/50" aria-busy="true" data-testid="options-loading" />
    return <OptionsSetup number={number} state={state} />
  }

  const active = activeOptions(plan)
  const earlier = earlierOptions(plan)
  const versionsOf = (id: string) => state.options.find((o) => o.id === id)?.versions ?? []
  const current = [...active, ...earlier].find((o) => o.id === sel) ?? active.find((o) => o.id === plan.picked) ?? active[0] ?? earlier[0]
  const archived = !active.some((o) => o.id === current.id)
  const multi = active.length > 1
  const builtActive = active.filter((o) => versionsOf(o.id).length > 0)
  const built = new Set(builtActive.map((o) => o.id))
  const picked = active.some((o) => o.id === plan.picked) ? plan.picked : null
  const versions = versionsOf(current.id)
  const doPick = (id: string) => pick.mutate(id, { onSuccess: () => { setSel(id); setSide(false) } })
  const canRebuild = parked && !busy

  // One roving set per tablist: each list holds only its own tabs. A list without the selected tab keeps its first tab in the Tab order.
  const tabsFor = (list: PlannedOption[]) => {
    const ids = list.map((o) => o.id)
    const at = ids.includes(current.id) ? current.id : ids[0]
    return rovingTabs(ids, at, setSel)
  }
  const activeTabs = tabsFor(active)
  const earlierTabs = tabsFor(earlier)
  const tab = (o: PlannedOption, optionTabs: ReturnType<typeof rovingTabs>) => {
    const js = optionJobState(state.jobs, o.id)
    const dot = js === 'building' ? 'bg-brand animate-pulse' : js === 'failed' ? 'bg-status-fail-text' : plan.picked === o.id && !archived ? 'bg-status-ok-text' : 'bg-muted-foreground/40'
    return (
      <Button
        key={o.id} role="tab" aria-selected={o.id === current.id} size="sm" className="max-md:h-11" data-testid={`tab-${o.id}`} tabIndex={optionTabs.tabIndex(o.id)}
        variant={o.id === current.id ? 'secondary' : 'ghost'} onClick={() => setSel(o.id)}
      >
        <span className={`size-2 rounded-full ${dot}`} aria-hidden />
        {optionLabel(o)}
        <span className="sr-only">{js === 'building' ? ' (building)' : js === 'failed' ? ' (failed)' : o.id === picked ? ' (picked)' : ''}</span>
      </Button>
    )
  }

  const body = versions.length === 0 ? (
    <div className="space-y-2">
      <OptionPending number={number} state={state} option={current} parked={parked} />
      <JobsList jobs={state.jobs} />
    </div>
  ) : (
    <OptionView
      key={current.id} number={number} state={state} option={current.id} parked={parked} versions={versions}
      info={{ name: current.name, direction: current.direction, picked: picked === current.id, archived, multi }}
      bring={archived ? [] : bringChoices(plan, current.id, built)} picking={pick.isPending} onPick={() => doPick(current.id)}
    />
  )

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-1.5">
        {(active.length > 1 || earlier.length > 0) && (
          <div className="flex flex-wrap items-center gap-1.5" role="tablist" aria-label="Options" onKeyDown={activeTabs.onKeyDown}>{active.map((o) => tab(o, activeTabs))}</div>
        )}
        <div className="ml-auto flex flex-wrap items-center gap-1.5">
          {multi && builtActive.length > 1 && (
            <Button
              variant={side ? 'secondary' : 'outline'} size="sm" className="hidden md:inline-flex" aria-pressed={side}
              data-testid="side-toggle" onClick={() => setSide((v) => !v)}
            >
              <Columns2Icon /> Side by side
            </Button>
          )}
          {canRebuild && (
            <Button
              variant={plan.brief_changed ? 'default' : 'outline'} size="sm" className="max-md:hidden" data-testid="rebuild-options"
              onClick={() => setRebuilding(true)}
            >
              <RotateCcwIcon /> Rebuild options from brief
            </Button>
          )}
          <OverflowMenu
            testId="canvas-more-actions"
            items={canRebuild ? [{ id: 'rebuild-options', label: 'Rebuild options from brief', icon: <RotateCcwIcon />, onSelect: () => setRebuilding(true) }] : []}
          />
        </div>
      </div>
      {multi && builtActive.length > 1 && (
        <p data-testid="no-side-by-side-note" className="text-xs text-muted-foreground md:hidden">
          Options side by side need a wider screen. Switch between the options with the tabs.
        </p>
      )}
      {plan.brief_changed && canRebuild && (
        <p data-testid="brief-changed-note" className="text-xs text-muted-foreground">The brief changed since these options were built. Rebuild them, or ask for the change in one option.</p>
      )}
      {earlier.length > 0 && (
        <details data-testid="earlier-rounds" className="rounded-xl border bg-card p-2 text-sm" open={archived}>
          <summary className="cursor-pointer font-medium max-md:py-2">Earlier rounds ({earlier.length})</summary>
          <div className="mt-2 flex flex-wrap items-center gap-1.5" role="tablist" aria-label="Earlier options" onKeyDown={earlierTabs.onKeyDown}>{earlier.map((o) => tab(o, earlierTabs))}</div>
        </details>
      )}
      {side && multi ? (
        <>
          <div className="hidden md:block">
            <SideBySide number={number} options={builtActive} versionsOf={versionsOf} picked={picked} picking={pick.isPending} onPick={doPick} />
          </div>
          <div className="md:hidden">{body}</div>
        </>
      ) : body}
      <Dialog open={rebuilding} onOpenChange={setRebuilding}>
        <DialogContent className="max-h-[92dvh] w-full max-w-[calc(100%-1rem)] overflow-y-auto sm:max-w-3xl" data-testid="rebuild-dialog">
          <DialogHeader>
            <DialogTitle>Rebuild options from brief</DialogTitle>
            <DialogDescription>Earlier options and versions stay in history.</DialogDescription>
          </DialogHeader>
          <OptionsSetup number={number} state={state} rebuild onStarted={() => { setRebuilding(false); setSel(null) }} />
        </DialogContent>
      </Dialog>
    </div>
  )
}
