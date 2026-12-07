// The canvas of the design studio: build option A from the approved brief, the demo in its sandboxed frame with comment
// pins, a side chat, "Apply changes" (pins + chat + brief edit → the next version), versions and compare.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  CameraIcon, CircleAlertIcon, GitCompareIcon, HammerIcon, Loader2Icon, MapPinIcon, MonitorIcon, PaletteIcon, RotateCcwIcon,
  ScanEyeIcon, SparklesIcon,
} from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Toggle } from '@/components/ui/toggle'
import type { Pin, StudioJob, StudioState } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { ChatPanel } from './ChatPanel'
import { CompareView } from './CompareView'
import { DemoFrame } from './DemoFrame'
import {
  useAddPin, useApplyChanges, useBrief, useBuildOption, useDecideFinding, useDesignChat, useDesignOption, usePatchPin, usePins,
  useRestoreVersion, useReview, useSendChat, useShots, useStartReview, useTakeShots,
} from './hooks'
import { PinsPanel } from './PinsPanel'
import { ReviewPanel } from './ReviewPanel'
import { ShotsGallery } from './ShotsGallery'
import { applyLabel, applyPreview, framePins, isFromFrame, parsePinMessage, type PinClick } from './pins'
import { APPLY_CAP_USD, compareDefault, latestVersion, versionLabel } from './versions'

type View = 'demo' | 'shots' | 'review'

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
      <span className="min-w-0 flex-1">{what} <span className="text-muted-foreground">(job {job.id}, up to {formatCost(job.cap_usd)})</span></span>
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

function BuildCard({ number, option, parked, paused }: { number: number; option: string; parked: boolean; paused: boolean }) {
  const detail = useDesignOption(number, option, parked)
  const brief = useBrief(number, parked)
  const build = useBuildOption(number, option)
  const name = `option ${option.toUpperCase()}`
  const b = brief.data
  if (detail.data?.building) {
    return <Working job={detail.data.building} what={`Building ${name} from the brief…`} />
  }
  const failed = detail.data?.failed
  const canBuild = parked && b?.approved && b.has_ui && !paused
  return (
    <div className="space-y-3">
      {failed && <Failed job={failed} onRetry={() => build.mutate()} retrying={build.isPending} retryLabel="Retry build" />}
      <EmptyCard>
        <p className="text-sm font-medium">No demos yet</p>
        <p className="text-sm text-muted-foreground">
          {!parked ? 'This design is closed.'
            : b && !b.has_ui ? 'The brief says this feature has no UI, so there is nothing to build.'
            : b?.approved ? `Build ${name} from the approved brief: a clickable demo with every screen and state.`
            : 'Approve the brief to build a demo from it.'}
        </p>
        {canBuild && (
          <Button className="max-md:h-11" data-testid="build-option" disabled={build.isPending} onClick={() => build.mutate()}>
            <HammerIcon /> Build {name}
          </Button>
        )}
        {parked && paused && b?.approved && <p className="text-xs text-status-fail-text">The run budget is used up. Raise it to build.</p>}
      </EmptyCard>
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

function OptionView({ number, state, option, parked, versions }: {
  number: number; state: StudioState; option: string; parked: boolean; versions: string[]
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
  const frameRef = useRef<HTMLIFrameElement>(null)

  const latest = latestVersion(versions) ?? versions[0]
  const version = picked && versions.includes(picked) ? picked : latest
  const meta = detail.data?.versions.find((v) => v.id === version)
  const building = detail.data?.building ?? null
  const editable = parked && version === latest && !building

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
  const reviewQ = useReview(number, option, version, parked)
  const startReview = useStartReview(number, option, version)
  const decide = useDecideFinding(number, option, version)
  const reviewRunning = reviewQ.data?.review?.status === 'running'
  const toDecide = (reviewQ.data?.findings ?? []).filter((f) => f.status === 'proposed').length

  const preview = applyPreview(pins, chatQ.data?.messages ?? [])
  const briefChanged = detail.data?.brief_changed ?? false
  const hasWork = preview.pins + preview.messages > 0 || briefChanged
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
  const comparing = pair !== null
  const toggleCompare = () => setPair((p) => (p ? null : compareDefault(versions)))

  return (
    <div className="space-y-3" data-testid="design-canvas">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium">Option {option.toUpperCase()}</span>
        <select
          aria-label="Version" data-testid="version-select" value={version} onChange={(e) => setPicked(e.target.value)}
          className="h-8 rounded-lg border bg-background px-2 text-sm max-md:h-11"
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
            <Button variant="outline" size="sm" className="max-md:h-11" data-testid="restore-version" disabled={restore.isPending} onClick={() => restore.mutate(version)}>
              <RotateCcwIcon /> Restore {version} as a new version
            </Button>
          )}
          {versions.length > 1 && (
            <Button
              variant={comparing ? 'secondary' : 'outline'} size="sm" className="hidden md:inline-flex" aria-pressed={comparing}
              data-testid="compare-toggle" onClick={toggleCompare}
            >
              <GitCompareIcon /> Compare
            </Button>
          )}
          {editable && (
            <Toggle
              pressed={pinMode} onPressedChange={setPinMode} variant="outline" size="sm" className="max-md:h-11" data-testid="pin-mode"
              aria-label="Add pins"
            >
              <MapPinIcon /> Add pins
            </Toggle>
          )}
        </div>
      </div>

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
          <div role="tablist" aria-label="Demo views" className="flex flex-wrap items-center gap-1.5">
            {([
              ['demo', 'Demo', <MonitorIcon key="i" />, 0], ['shots', 'Screenshots', <CameraIcon key="i" />, 0],
              ['review', 'Review', <ScanEyeIcon key="i" />, toDecide],
            ] as const).map(([id, label, icon, count]) => (
              <Button
                key={id} role="tab" size="sm" variant={view === id ? 'secondary' : 'ghost'} aria-selected={view === id}
                data-testid={`view-${id}`} className="max-md:h-11" onClick={() => setView(id)}
              >
                {icon} {label}
                {count > 0 && <span data-testid="view-review-count" className="rounded-full bg-brand px-1.5 text-xs text-brand-foreground tabular-nums">{count}</span>}
              </Button>
            ))}
          </div>
          {view === 'shots' && (
            <ShotsGallery
              number={number} option={option} version={version} state={shotsQ.data} loading={shotsQ.isPending}
              canTake={parked && !reviewRunning} taking={takeShots.isPending} onTake={() => takeShots.mutate()}
            />
          )}
          {view === 'review' && (
            <ReviewPanel
              state={reviewQ.data} loading={reviewQ.isPending} error={reviewQ.isError ? errorText(reviewQ.error, 'Could not load the review') : null}
              editable={editable} paused={state.paused} starting={startReview.isPending} deciding={decide.isPending}
              onReview={() => startReview.mutate()}
              onAccept={(p) => decide.mutate({ id: p.id, body: { action: 'accept' } })}
              onDismiss={(p, reason) => decide.mutate({ id: p.id, body: { action: 'dismiss', reason } })}
            />
          )}
          <div className={`overflow-hidden rounded-xl border ${pinMode && editable ? 'ring-2 ring-brand/50' : ''} ${view === 'demo' ? '' : 'hidden'}`}>
            <DemoFrame
              number={number} option={option} version={version} className="h-[60dvh]" frameRef={frameRef}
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
              <SparklesIcon /> {applyLabel(preview, briefChanged)}
            </Button>
            <p className="text-xs text-muted-foreground" data-testid="apply-hint">
              {state.paused ? 'The run budget is used up. Raise it to go on.'
                : !editable ? (version === latest ? 'A job is running.' : `Only ${latest} can be changed. Restore ${version} to start from it.`)
                : !hasWork ? 'Add pins or chat about the demo, then apply them together.'
                : `Writes ${briefChanged && !preview.pins && !preview.messages ? 'the brief edit' : 'the changes'} into a new version. Up to ${formatCost(APPLY_CAP_USD)}.`}
            </p>
          </div>
          <PinsPanel
            pins={pins} loading={pinsQ.isPending} error={pinsQ.isError ? errorText(pinsQ.error, 'Could not load the pins') : null}
            editable={editable} draft={draft} saving={addPin.isPending} focused={focused}
            onFocus={(id) => setFocusOn({ version, id })}
            onSaveDraft={(text) => draft && addPin.mutate({ selector: draft.selector, rx: draft.rx, ry: draft.ry, text }, { onSuccess: () => setDraft(null) })}
            onCancelDraft={() => setDraft(null)}
            onToggle={(p) => patchPin.mutate({ id: p.id, body: { status: p.status === 'open' ? 'resolved' : 'open' } })}
          />
          <ChatPanel
            messages={chatQ.data?.messages ?? []} loading={chatQ.isPending}
            error={chatQ.isError ? errorText(chatQ.error, 'Could not load the chat') : null}
            editable={editable} sending={send.isPending} paused={chatQ.data?.paused ?? false}
            onSend={(text, done) => send.mutate(text, { onSuccess: done })}
          />
        </div>
      </div>
      <JobsList jobs={state.jobs} />
    </div>
  )
}

export function Canvas({ number, state }: { number: number; state: StudioState }) {
  const [picked, setPicked] = useState<string | null>(null)
  const parked = state.status === 'waiting'
  const option = state.options.find((o) => o.id === picked) ?? state.options[0]
  const optionId = option?.id ?? 'a'
  if (!option || option.versions.length === 0) {
    return <BuildCard number={number} option={optionId} parked={parked} paused={state.paused} />
  }
  return (
    <div className="space-y-2">
      {state.options.length > 1 && (
        <div className="flex flex-wrap items-center gap-1.5" role="tablist" aria-label="Options">
          {state.options.map((o) => (
            <Button
              key={o.id} role="tab" aria-selected={o.id === option.id} size="sm" className="max-md:h-11"
              variant={o.id === option.id ? 'secondary' : 'ghost'} onClick={() => setPicked(o.id)}
            >
              Option {o.id}
            </Button>
          ))}
        </div>
      )}
      <OptionView key={option.id} number={number} state={state} option={option.id} parked={parked} versions={option.versions} />
    </div>
  )
}
