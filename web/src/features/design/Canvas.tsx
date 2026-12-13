// The overview canvas of the design studio: build option A from the approved brief, the demo in its sandboxed frame with
// markers for the open changes, the changes list (decide, undo, review), "Apply changes" (the same box as the focus view,
// and the new version shows here when it is ready), the screens list, versions and compare. Requesting changes and the chat
// are in the focus view ("Open full screen", FocusViewPage.tsx).
import { lockedReason } from './lockedReason'
import { useMemo, useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import {
  CameraIcon, CircleAlertIcon, ExpandIcon, GitCompareIcon, MonitorIcon, PaletteIcon,
  RotateCcwIcon, CheckCircle2Icon, Columns2Icon, Loader2Icon,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { OverflowMenu } from './OverflowMenu'
import { rovingTabs } from './roving'
import type { Pin, PlannedOption, StudioJob, StudioState } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { formatCost } from '@/lib/format-run'
import { CompareView } from './CompareView'
import { DemoFrame } from './DemoFrame'
import {
  useApplyChanges, useBrief, useBuildOption, useDecideFinding, useDecideFindings, useDesignOption, usePatchPin,
  usePins, useRestoreVersion, useReview, useSendChat, useShots, useScreenApproval, useScreens, useShotOverride, useStartReview, useTakeShots, useOptionsPlan,
  usePickOption,
} from './hooks'
import { activeOptions, earlierOptions, failedJob, optionJobState, optionLabel, planFromState } from './options'
import { OptionsSetup } from './OptionsSetup'
import { ChangesPanel } from './ChangesPanel'
import { ReviewStatus } from './ReviewStatus'
import { ApplyBox, applyHint } from './FocusPanel'
import { ScreensList } from './ScreensList'
import { UnreachedBox } from './UnreachedBox'
import { ShotsGallery } from './ShotsGallery'
import { SideBySide } from './SideBySide'
import { applyPreview, briefScreenStates, demoHash, focusSearch } from './pins'
import { FocusScreensList } from './FocusScreensList'
import { useDemoBridge } from './useDemoBridge'
import { compareDefault, latestVersion, nextVersion, versionLabel, VERSION_SELECT_CLASS } from './versions'
import { landedLine, Working } from './Working'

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
  const running = state.jobs.find((j) => j.option === option.id && j.kind === 'build' && (j.status === 'running' || j.phase === 'selfcheck' || j.phase === 'screenshots'))
  const failed = failedJob(state.jobs, option.id)
  // the job says succeeded while its self-check still runs and the version is not written yet: the server refuses a second build then
  const lastBuild = [...state.jobs].reverse().find((j) => j.option === option.id && j.kind === 'build')
  // the server's flag decides; the job-status guess only stands in while the option state has not loaded
  const detail = useDesignOption(number, option.id, parked)
  const finishing = detail.data?.finishing ?? lastBuild?.status === 'succeeded'
  if (running) return <Working number={number} job={running} what={`Building ${optionLabel(option)} from the brief…`} />
  return (
    <div className="space-y-3">
      {finishing && !failed && (
        <p role="status" data-testid="build-finishing" className="flex items-center gap-2 text-sm text-muted-foreground">
          <Loader2Icon className="size-4 shrink-0 animate-spin text-brand" aria-hidden /> The build of {optionLabel(option)} is finishing: its check is running. If this lasts more than a few minutes, reload the page; the Build button comes back when the check has ended.
        </p>
      )}
      {failed && <Failed job={failed} onRetry={() => build.mutate()} retrying={build.isPending} retryLabel="Retry build" />}
      {!failed && !finishing && (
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

function OptionView({ number, state, option, parked, versions, info, picking = false, onPick }: {
  number: number; state: StudioState; option: string; parked: boolean; versions: string[]
  info?: OptionInfo; picking?: boolean; onPick?: () => void
}) {
  const detail = useDesignOption(number, option, parked)
  const [picked, setPicked] = useState<string | null>(null)
  // a focused item belongs to the version it was picked on: another version starts clean
  const [focusOn, setFocusOn] = useState<{ version: string; id: string } | null>(null)
  const [pair, setPair] = useState<[string, string] | null>(null)
  const [view, setView] = useState<View>('demo')
  const [askedReview, setAskedReview] = useState<string | null>(null)
  // the screen and state the demo shows: an item of the changes list jumps it there (`#screen=…&state=…`)
  const [hash, setHash] = useState('')

  const latest = latestVersion(versions) ?? versions[0]
  const version = picked && versions.includes(picked) ? picked : latest
  const meta = detail.data?.versions.find((v) => v.id === version)
  const building = detail.data?.building ?? null
  const needsPick = !!info && info.multi && !info.picked && !info.archived
  const blockedWhy = info?.archived ? 'archived' as const : needsPick ? 'needsPick' as const : undefined
  const editable = parked && version === latest && !building && !info?.archived && !needsPick

  const pinsQ = usePins(number, option, version)
  const pins: Pin[] = useMemo(() => pinsQ.data ?? [], [pinsQ.data])
  const focused = focusOn?.version === version ? focusOn.id : null
  const patchPin = usePatchPin(number, option, version)
  const send = useSendChat(number, option, version)
  const apply = useApplyChanges(number, option)
  const restore = useRestoreVersion(number, option, setPicked)
  const shotsQ = useShots(number, option, version, parked)
  const briefQ = useBrief(number, parked)
  const repo = useRepoId()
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

  const approvedCount = applyPreview(pins)
  const briefChanged = detail.data?.brief_changed ?? false
  const hasWork = approvedCount > 0 || briefChanged
  const canApply = editable && hasWork && !state.paused
  const hint = applyHint({
    paused: state.paused, archived: !!info?.archived, needsPick, editable, isLatest: version === latest, latest, version, hasWork, briefChanged,
    approved: approvedCount,
  })
  const startApply = () => apply.mutate(version, { onSuccess: () => setPicked(null) })
  const { frameRef, onLoad } = useDemoBridge({ mode: false, pins, focused })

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
          className={VERSION_SELECT_CLASS}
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
            testId="option-more-actions" label="Version actions"
            items={parked && version !== latest && !building
              ? [{ id: 'restore-version', label: `Restore ${version} as a new version`, icon: <RotateCcwIcon />, disabled: restore.isPending, reason: 'Restoring…', onSelect: () => restore.mutate(version) }]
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
          <Button
            variant="outline" size="sm" className="max-md:h-11" data-testid="open-focus" nativeButton={false}
            render={<Link to={repoPath(repo, `/design/${number}/view`) + focusSearch({ option, version })} target="_blank" rel="noopener" />}
          >
            <ExpandIcon /> Open full screen
          </Button>
        </div>
      </div>

      {versions.length > 1 && (
        <p data-testid="no-compare-note" className="text-xs text-muted-foreground md:hidden">
          Comparing versions side by side needs a wider screen. Use the version menu to switch.
        </p>
      )}
      {info?.direction && <p data-testid="option-direction" className="text-sm text-muted-foreground">{info.direction}</p>}
      {building && <Working number={number} job={building} what={building.kind === 'apply' ? `Applying changes into ${building.version ?? 'the next version'}…` : 'Building…'} />}
      {!building && detail.data?.failed && detail.data.failed.kind === 'apply' && (
        <Failed job={detail.data.failed} onRetry={startApply} retrying={apply.isPending} retryLabel="Try again" />
      )}
      <UnreachedBox
        meta={meta} editable={editable} busy={shotOverride.isPending} asking={send.isPending}
        onOverride={(screen, state, reason) => shotOverride.mutate({ body: { screen, state, reason } })}
        onAskDesigner={(names) => send.mutate({ text: askDesignerText(names) }, {
          onSuccess: () => toast.success('Asked the designer', { description: 'Their answer shows in the chat of the full screen view.' }),
        })}
      />
      {meta?.kind === 'apply' && (() => {
        const job = state.jobs.find((j) => j.kind === 'apply' && j.option === option && j.version === version)
        const line = job ? landedLine(job, pins) : null
        return line ? <p className="text-xs font-medium" data-testid="version-landed">{line}</p> : null
      })()}
      {meta?.summary && meta.kind === 'apply' && <p className="text-xs text-muted-foreground" data-testid="version-summary">{meta.summary}</p>}

      {comparing && pair ? (
        <CompareView number={number} option={option} versions={versions} metas={detail.data?.versions ?? []} left={pair[0]} right={pair[1]} onChange={(l, r) => setPair([l, r])} />
      ) : null}

      <div className={comparing ? 'grid gap-4 md:hidden lg:grid-cols-[minmax(0,1fr)_22rem]' : 'grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]'}>
        <div className="min-w-0 space-y-2">
          <div role="tablist" aria-label="Demo views" className="flex flex-wrap items-center gap-1.5" onKeyDown={viewTabs.onKeyDown}>
            {([
              ['demo', 'Demo', <MonitorIcon key="i" />], ['shots', 'Screenshots', <CameraIcon key="i" />],
            ] as const).map(([id, label, icon]) => (
              <Button
                key={id} role="tab" size="sm" variant={view === id ? 'secondary' : 'ghost'} aria-selected={view === id}
                id={`view-tab-${id}`} aria-controls={`view-panel-${id}`} data-testid={`view-${id}`} className="max-md:h-11" tabIndex={viewTabs.tabIndex(id)} onClick={() => setView(id)}
              >
                {icon} {label}
              </Button>
            ))}
          </div>
          {view === 'shots' && (
            <div id="view-panel-shots" role="tabpanel" aria-labelledby="view-tab-shots">
            <ShotsGallery
              number={number} option={option} version={version} state={shotsQ.data} loading={shotsQ.isPending}
              canTake={parked && !reviewRunning} taking={takeShots.isPending} onTake={() => takeShots.mutate()}
            />
            </div>
          )}
          <div id="view-panel-demo" role="tabpanel" aria-labelledby="view-tab-demo" className={`overflow-hidden rounded-xl border ${view === 'demo' ? '' : 'hidden'}`}>
            <DemoFrame
              number={number} option={option} version={version} hash={hash} className="h-[60dvh]" frameRef={frameRef} onLoad={onLoad}
            />
          </div>
        </div>
        <div className="space-y-3">
          {parked && (
            <ApplyBox
              approved={approvedCount} briefChanged={briefChanged} canApply={canApply} applying={apply.isPending} hint={hint}
              onApply={startApply}
            />
          )}
          <ChangesPanel
            pins={pins} loading={pinsQ.isPending} error={pinsQ.isError ? errorText(pinsQ.error, 'Could not load the changes') : null}
            editable={editable} draft={null} saving={false} focused={focused} deciding={decide.isPending || decideMany.isPending}
            onFocus={(id) => setFocusOn({ version, id })}
            onJump={(p) => { setView('demo'); setHash(demoHash(p.screen, p.state)); setFocusOn({ version, id: p.id }) }}
            blocked={blockedWhy}
            onSaveDraft={() => undefined} onCancelDraft={() => undefined}
            onHold={(p, status) => patchPin.mutate({ id: p.id, body: { status } })}
            onDecide={(p, action, reason) => decide.mutate({ id: p.id, body: { action, ...(reason ? { reason } : {}) } })}
            onBulk={(body) => decideMany.mutate(body)}
          >
            <ScreensList
              number={number} option={option} version={latest} state={screensQ.data} loading={screensQ.isPending}
              editable={editable && !reviewRunning} lockedReason={lockedReason({ parked, isLatest: version === latest, building, archived: info?.archived, needsPick, reviewRunning })} busy={approval.isPending || shotOverride.isPending}
              onApprove={(screen) => approval.mutate({ screen })} onReopen={(screen) => approval.mutate({ screen, reopen: true })}
              onOverride={(screen, state, reason) => shotOverride.mutate(
                reason === null ? { body: { screen, state }, clear: true } : { body: { screen, state, reason } },
              )}
            />
            <ReviewStatus
              state={reviewQ.data} loading={reviewQ.isPending} error={reviewQ.isError ? errorText(reviewQ.error, 'Could not load the review') : null}
              editable={editable} paused={state.paused} starting={startReview.isPending} cost={reviewCost}
              waiting={approvedCount} nextVersion={nextVersion(latest)}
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
                  toast.success('Asked the designer', { description: 'Their answer shows in the chat of the full screen view.' })
                },
              })}
            />
          </ChangesPanel>
          {parked && (
            <FocusScreensList
              number={number} option={option} version={version} screens={briefScreenStates(briefQ.data?.markdown ?? '')}
              unreached={shotsQ.data?.unreached} shotsStatus={shotsQ.data?.status}
            />
          )}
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
      picking={pick.isPending} onPick={() => doPick(current.id)}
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
            testId="canvas-more-actions" label="Options actions"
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
