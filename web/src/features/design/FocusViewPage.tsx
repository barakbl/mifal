// The focus view at /r/:repo/design/:issue/view: one demo at real size in a new tab (docs/design-studio.md, "Focus view").
// The demo stays in the same sandboxed frame as on the studio page; mifal's toolbar and panel are around it. The view
// (phone / iPhone closed / iPhone open / desktop), theme, screen, state, option and version are in the URL, so a link reopens the same view.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { toast } from 'sonner'
import {
  ArrowLeftIcon, CrosshairIcon, MonitorIcon, MoonIcon, RotateCcwIcon, SmartphoneIcon, SunIcon, TabletIcon, TabletSmartphoneIcon, ChevronUpIcon, ChevronDownIcon, Loader2Icon, UploadIcon,
} from 'lucide-react'
import NotFound from '@/app/NotFound'
import { Button } from '@/components/ui/button'
import { DisabledReason } from '@/components/hint'
import { lockedReason } from './lockedReason'
import { Toggle } from '@/components/ui/toggle'
import { usePageTitle } from '@/hooks/use-page-title'
import { useIsMobile } from '@/hooks/use-mobile'
import { HttpError } from '@/lib/api/client'
import type { ChatMessage, Pin } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { ChangesPanel } from './ChangesPanel'
import { ReopenApplyConfirm } from './ReopenApplyConfirm'
import { ChatDock } from './ChatDock'
import { ChatPanel } from './ChatPanel'
import { FOCUS_KEY, contextBadges, promptsFor } from './chatContext'
import { DemoFrame } from './DemoFrame'
import { ApplyBox, applyHint, FocusPanel, type PanelTab } from './FocusPanel'
import {
  useAddPin, useAddSuggestion, useApplyChanges, useBrief, useDecideFinding, useDecideFindings, useDesign, useDesignChat, useDesignOption,
  useOptionsPlan, usePatchPin, usePins, useSendChat, useShots,
} from './hooks'
import { InspectorBox } from './InspectorBox'
import { OverflowMenu } from './OverflowMenu'
import { PublishDialog } from './PublishDialog'
import { activeOptions, bringChoices } from './options'
import {
  applyPreview, briefScreenStates, demoHash, FOCUS_VIEWS, screenNames, focusSearch, isUnreached, parseFocusSearch, viewportOf, type FocusParams, type FocusView,
  type PinClick,
} from './pins'
import { useDemoBridge } from './useDemoBridge'
import { latestVersion, versionLabel } from './versions'
import { Working } from './Working'

const DESKTOP_WIDTH = 1280
const PHONE_WIDTH = 360
const SHEET_PEEK = 48
const VIEW_ICON: Record<FocusView, ReactNode> = {
  phone: <SmartphoneIcon />, 'iphone-closed': <TabletSmartphoneIcon />, 'iphone-open': <TabletIcon />, desktop: <MonitorIcon />,
}

const errorText = (e: unknown, fallback: string) => (e instanceof Error ? e.message : fallback)

/** The size of an element, kept up to date (the window's size where ResizeObserver is missing). */
function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [size, setSize] = useState({ width: 0, height: 0 })
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const read = () => setSize({ width: el.clientWidth, height: el.clientHeight })
    read()
    if (typeof ResizeObserver === 'undefined') { window.addEventListener('resize', read); return () => window.removeEventListener('resize', read) }
    const ro = new ResizeObserver(read)
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, size] as const
}

export default function FocusViewPage() {
  const { issue = '' } = useParams()
  const number = Number(issue)
  const valid = Number.isInteger(number) && number > 0
  const repo = useRepoId()
  const design = useDesign(number, valid)
  const parked = design.data?.status === 'waiting'
  const plan = useOptionsPlan(number, valid && parked)
  const [search] = useSearchParams()
  const wanted = parseFocusSearch(search).option
  const built = (design.data?.options ?? []).filter((o) => o.versions.length > 0)
  const pickedId = plan.data?.picked ?? null
  const option = built.find((o) => o.id === wanted) ?? built.find((o) => o.id === pickedId) ?? built[0]
  usePageTitle(valid ? [`#${number} design`, 'Full screen'] : ['Not found'])
  if (!valid) return <NotFound />
  if (design.error instanceof HttpError && design.error.status === 404) return <NotFound />
  if (!design.data || !option) {
    return (
      <div className="grid min-h-dvh place-items-center bg-background p-6 text-center text-sm text-muted-foreground" data-testid="focus-empty">
        {design.isError ? (
          <p role="alert" className="text-status-fail-text">{errorText(design.error, 'Could not load the design studio.')}</p>
        ) : design.isPending || plan.isPending ? (
          <div className="h-40 w-full max-w-sm animate-pulse rounded-xl bg-muted/50" aria-busy="true" />
        ) : (
          <div className="space-y-3">
            <p>Nothing is built yet, so there is no demo to show.</p>
            <Button variant="outline" className="max-md:h-11" nativeButton={false} render={<Link to={repoPath(repo, `/design/${number}`)} />}>Back to the studio</Button>
          </div>
        )}
      </div>
    )
  }
  const active = activeOptions(plan.data)
  const archived = plan.data ? active.length > 0 && !active.some((o) => o.id === option.id) : false
  const multi = active.length > 1
  const needsPick = multi && !archived && pickedId !== option.id
  return (
    <FocusView
      key={option.id} number={number} option={option.id} versions={option.versions} parked={parked} paused={design.data.paused}
      archived={archived} needsPick={needsPick}
      bring={archived ? [] : bringChoices(plan.data ?? undefined, option.id, new Set(built.map((o) => o.id)))}
    />
  )
}

function FocusView({ number, option, versions, parked, paused, archived, needsPick, bring }: {
  number: number; option: string; versions: string[]; parked: boolean; paused: boolean; archived: boolean; needsPick: boolean
  /** the other built options of this round: a chat message can bring an idea over from one of them */
  bring: { id: string; label: string }[]
}) {
  const repo = useRepoId()
  const phone = useIsMobile()
  const [search, setSearch] = useSearchParams()
  const params = parseFocusSearch(search)
  const latest = latestVersion(versions) ?? versions[0]
  const version = versions.includes(params.version) ? params.version : latest
  const detail = useDesignOption(number, option, parked)
  const building = detail.data?.building ?? null
  const editable = parked && version === latest && !building && !archived && !needsPick
  const brief = useBrief(number, parked)
  const shots = useShots(number, option, version)
  const pinsQ = usePins(number, option, version)
  const chatQ = useDesignChat(number, option, version)
  const pins: Pin[] = useMemo(() => pinsQ.data ?? [], [pinsQ.data])
  const addPin = useAddPin(number, option, version)
  const addSuggestion = useAddSuggestion(number, option, version)
  const patchPin = usePatchPin(number, option, version)
  const decide = useDecideFinding(number, option, version)
  const decideMany = useDecideFindings(number, option, version)
  const send = useSendChat(number, option, version)
  const apply = useApplyChanges(number, option)

  const [inspect, setInspect] = useState(false)
  const [picked, setPicked] = useState<{ click: PinClick; rect: DOMRect | null } | null>(null)
  const [focusId, setFocusId] = useState<string | null>(null)
  const [tab, setTab] = useState<PanelTab>('chat')
  const [sheet, setSheet] = useState(false)
  const [publishing, setPublishing] = useState(false)
  const [openChat, setOpenChat] = useState(0) // bumped to open a collapsed dock
  const [areaRef, area] = useSize<HTMLDivElement>()

  // the URL is the state: a change writes it (replacing the entry, so Back leaves the view)
  const paramsRef = useRef<FocusParams>(params)
  useEffect(() => { paramsRef.current = { ...params, option, version } })
  const update = useCallback((patch: Partial<FocusParams>) => {
    setSearch(focusSearch({ ...paramsRef.current, ...patch }), { replace: true })
  }, [setSearch])

  // after Apply the frame moves to the new version (when it was on the one that was latest)
  const prevLatest = useRef(latest)
  useEffect(() => {
    const prev = prevLatest.current
    prevLatest.current = latest
    if (prev !== latest && paramsRef.current.version === prev) update({ version: latest })
  }, [latest, update])

  const theme = params.theme
  const viewport = viewportOf(params.view)
  const bridge = useDemoBridge({
    mode: inspect && editable, inspect: true, pins, focused: focusId, theme,
    onClick: (click) => setPicked({ click, rect: bridgeRect() }),
  })
  const bridgeRect = () => bridge.frameRef.current?.getBoundingClientRect() ?? null

  const screens = useMemo(() => briefScreenStates(brief.data?.markdown ?? ''), [brief.data?.markdown])
  const pickerIndex = screens.findIndex((s) => s.screen === params.screen && s.state === params.state)
  const label = (s: { screen: string; state: string }) => `${[s.screen, s.state].filter(Boolean).join(' · ')}${isUnreached(shots.data?.unreached, s) ? ' (not reached)' : ''}`
  const hash = demoHash(params.screen, params.state)

  const approved = applyPreview(pins)
  const briefChanged = detail.data?.brief_changed ?? false
  const hasWork = approved > 0 || briefChanged
  const canApply = editable && hasWork && !paused
  const meta = detail.data?.versions.find((v) => v.id === version)
  const failedApply = !building && detail.data?.failed?.kind === 'apply' ? detail.data.failed : null
  const meta0 = (id: string) => detail.data?.versions.find((v) => v.id === id)
  usePageTitle([`#${number} design`, `Option ${option.toUpperCase()} ${version}`])

  const element = (c: PinClick) => ({
    selector: c.selector, text: c.text ?? '', label: c.label, screen: params.screen, state: params.state, viewport, theme,
  })
  const ask = (text: string) => {
    if (!picked) return
    const el = element(picked.click)
    send.mutate({ text, element: el }, { onSuccess: () => { setPicked(null); setTab('chat'); setOpenChat((n) => n + 1); if (phone) setSheet(true) } })
  }
  const request = (text: string) => {
    if (!picked) return
    const c = picked.click
    addPin.mutate({ selector: c.selector, rx: c.rx, ry: c.ry, text, screen: params.screen, state: params.state, viewport }, {
      onSuccess: (pin) => { setPicked(null); setTab('changes'); if (phone) setSheet(true); setFocusId(pin.id); toast.success('Added to the changes list') },
    })
  }
  const addSuggestionFrom = (m: ChatMessage, i: number, text: string) => {
    const s = m.suggestions?.[i]
    if (!s) return
    addSuggestion.mutate({
      selector: s.selector ?? '', rx: 0.5, ry: 0.5, text, source: 'chat', screen: s.screen, state: s.state, viewport,
      from_suggestion: { message: m.id, index: i },
    }, { onSuccess: () => toast.success('Added to the changes list') })
  }

  const hint = applyHint({
    paused, archived, needsPick, editable, isLatest: version === latest, latest, version, hasWork, briefChanged, approved,
  })
  const chatPanel = (
    <ChatPanel
      className="[&_[role=log]]:max-h-[40dvh]"
      messages={chatQ.data?.messages ?? []} loading={chatQ.isPending} error={chatQ.isError ? errorText(chatQ.error, 'Could not load the chat') : null}
      editable={editable} sending={send.isPending} paused={chatQ.data?.paused ?? false}
      blocked={needsPick ? 'needsPick' : archived ? 'archived' : undefined}
      prompts={promptsFor('refine')}
      bringChoices={bring} onSend={(text, done, from) => send.mutate({ text, ...(from ? { bring_from: { option: from } } : {}) }, { onSuccess: done })}
      onAddSuggestion={addSuggestionFrom} addingSuggestion={addSuggestion.isPending}
    />
  )
  const changesPanel = (
    <>
      <ApplyBox
        approved={approved} briefChanged={briefChanged} canApply={canApply} applying={apply.isPending} hint={hint}
        onApply={() => apply.mutate(version)}
      />
      <ChangesPanel
        pins={pins} loading={pinsQ.isPending} error={pinsQ.isError ? errorText(pinsQ.error, 'Could not load the changes') : null}
        editable={editable} draft={null} saving={false} focused={focusId} deciding={decide.isPending || decideMany.isPending}
        onFocus={setFocusId}
        onJump={(p) => { setFocusId(p.id); if (p.screen) update({ screen: p.screen, state: p.state ?? '' }) }}
        blocked={needsPick ? 'needsPick' : archived ? 'archived' : undefined}
        onSaveDraft={() => undefined} onCancelDraft={() => undefined}
        onHold={(p, status) => patchPin.mutate({ id: p.id, body: { status } })}
        screenChoices={screenNames(screens)} onChooseScreen={(p, screen) => patchPin.mutate({ id: p.id, body: { screen } })}
        onDecide={(p, action, reason) => decide.mutate({ id: p.id, body: { action, ...(reason ? { reason } : {}) } })}
        onBulk={(body) => decideMany.mutate(body)}
      />
    </>
  )
  const panel = (
    <FocusPanel
      tab={tab} onTab={setTab} changesCount={pins.filter((p) => p.status === 'approved' || p.status === 'proposed').length}
      chat={chatPanel} changes={changesPanel}
      working={building ? <Working number={number} job={building} what={building.kind === 'apply' ? `Applying changes into ${building.version ?? 'the next version'}…` : 'Building…'} />
        : failedApply ? <p role="alert" data-testid="focus-apply-failed" className="rounded-xl border border-status-fail-text/30 p-3 text-sm text-status-fail-text">Applying failed{failedApply.error ? `: ${failedApply.error}` : ''}. Press Apply to try again.</p> : null}
    />
  )

  // -- the frame -------------------------------------------------------------------------------------------------
  const scaled = phone && params.view === 'desktop' && area.width > 0
  const scale = scaled ? area.width / DESKTOP_WIDTH : 1
  const areaHeight = Math.max(0, area.height - (phone ? SHEET_PEEK : 0)) // the sheet's handle covers the foot of the area
  // the iPhone sizes are a fixed frame (#1377): centred, scaled down to fit the width and the height of the area
  const fixedSize = FOCUS_VIEWS.find((v) => v.view === params.view && v.height !== null)
  const fixed = fixedSize && fixedSize.height !== null ? { width: fixedSize.width, height: fixedSize.height } : null
  const fit = fixed && area.width > 0 && areaHeight > 0 ? Math.min(1, area.width / fixed.width, areaHeight / fixed.height) : 1
  const frameStyle = fixed
    ? { width: fixed.width, height: fixed.height, transform: `scale(${fit})`, transformOrigin: '0 0', colorScheme: theme }
    : scaled
      ? { width: DESKTOP_WIDTH, height: areaHeight / scale, transform: `scale(${scale})`, transformOrigin: '0 0', colorScheme: theme }
      : { colorScheme: theme }
  const frame = (
    <DemoFrame
      number={number} option={option} version={version} hash={hash} frameRef={bridge.frameRef} onLoad={bridge.onLoad} style={frameStyle}
      className={cn('min-h-0', scaled || fixed ? 'h-auto w-auto max-w-none' : 'h-full w-full')}
    />
  )

  const themeToggle = () => update({ theme: theme === 'dark' ? 'light' : 'dark' })
  const segment = (on: boolean) => cn('max-md:hidden', on && 'bg-muted')

  return (
    <div className="relative flex h-dvh flex-col overflow-hidden bg-background" data-testid="focus-view">
      <ReopenApplyConfirm ask={apply.ask} pending={apply.isPending} onConfirm={() => apply.confirmReopen()} onCancel={apply.cancelReopen} />
      <header className="flex flex-wrap items-center gap-2 border-b px-3 py-2" data-testid="focus-toolbar">
        <Button
          variant="ghost" size="icon" className="size-9 max-md:size-11" aria-label="Back to the studio" data-testid="focus-back" nativeButton={false}
          render={<Link to={repoPath(repo, `/design/${number}`)} />}
        ><ArrowLeftIcon /></Button>
        <span className="text-sm font-medium" data-testid="focus-title">Option {option.toUpperCase()}</span>
        <select
          aria-label="Version" data-testid="focus-version" value={version} onChange={(e) => update({ version: e.target.value })}
          className="h-8 max-w-full rounded-lg border bg-background px-2 text-sm max-md:hidden"
        >
          {versions.map((v) => <option key={v} value={v}>{meta0(v) ? versionLabel(meta0(v)!) : v}</option>)}
        </select>
        <div className="flex items-center gap-1 max-md:hidden" role="group" aria-label="View">
          {FOCUS_VIEWS.map((v) => (
            <Button
              key={v.view} variant="outline" size="sm" className={cn(segment(params.view === v.view), 'max-lg:w-9 max-lg:px-0')} aria-pressed={params.view === v.view}
              aria-label={v.label} data-testid={`view-${v.view}`} onClick={() => update({ view: v.view })}
            >
              {VIEW_ICON[v.view]} <span className="max-lg:hidden">{v.label}</span>
            </Button>
          ))}
        </div>
        <div className="flex items-center gap-1 max-md:hidden" role="group" aria-label="Theme">
          <Button variant="outline" size="sm" className={segment(theme === 'light')} aria-pressed={theme === 'light'} data-testid="theme-light" onClick={() => update({ theme: 'light' })}>
            <SunIcon /> Light
          </Button>
          <Button variant="outline" size="sm" className={segment(theme === 'dark')} aria-pressed={theme === 'dark'} data-testid="theme-dark" onClick={() => update({ theme: 'dark' })}>
            <MoonIcon /> Dark
          </Button>
        </div>
        {screens.length > 0 && (
          <select
            aria-label="Screen and state" data-testid="screen-picker" value={pickerIndex < 0 ? '' : String(pickerIndex)}
            onChange={(e) => { const s = screens[Number(e.target.value)]; update(s ? { screen: s.screen, state: s.state } : { screen: '', state: '' }) }}
            className="h-8 min-w-0 max-w-[16rem] rounded-lg border bg-background px-2 text-sm max-md:order-last max-md:h-11 max-md:max-w-none max-md:flex-1 max-md:basis-full"
          >
            <option value="">Screen and state…</option>
            {screens.map((s, i) => <option key={`${s.screen}-${s.state}`} value={i}>{label(s)}</option>)}
          </select>
        )}
        <div className="ml-auto flex items-center gap-1.5">
          <DisabledReason reason={editable ? null : lockedReason({ parked, isLatest: version === latest, building, archived, needsPick })}>
            <Toggle
              pressed={inspect} onPressedChange={(on) => { setInspect(on); if (!on) setPicked(null) }} variant="outline" size="sm" disabled={!editable}
              className="max-md:h-11" data-testid="inspect-toggle" aria-label="Inspector"
            >
              <CrosshairIcon /> Inspect
            </Toggle>
          </DisabledReason>
          <Button variant="outline" size="sm" className="max-md:size-11 max-md:p-0" data-testid="focus-publish" aria-label="Publish" onClick={() => setPublishing(true)}>
            <UploadIcon /> <span className="max-md:hidden">Publish</span>
          </Button>
          <OverflowMenu
            testId="focus-more-actions" label="View actions"
            items={[
              ...FOCUS_VIEWS.filter((v) => v.view !== params.view).map((v) => ({
                id: `focus-view-${v.view}`, label: `${v.label} view`, icon: VIEW_ICON[v.view], onSelect: () => update({ view: v.view }),
              })),
              { id: 'focus-theme-toggle', label: theme === 'dark' ? 'Light theme' : 'Dark theme', icon: theme === 'dark' ? <SunIcon /> : <MoonIcon />, onSelect: themeToggle },
              ...versions.filter((v) => v !== version).map((v) => ({ id: `focus-version-${v}`, label: `Open ${v}`, icon: <RotateCcwIcon />, onSelect: () => update({ version: v }) })),
            ]}
          />
        </div>
      </header>
      <PublishDialog open={publishing} onOpenChange={setPublishing} number={number} option={option} version={version} />

      <div className="flex min-h-0 flex-1">
        <div
          ref={areaRef} data-testid="focus-area" data-view={params.view} data-theme-mode={theme}
          className={cn('relative min-w-0 flex-1 overflow-hidden bg-muted/40', phone && 'pb-12')}
        >
          {params.view === 'phone' ? (
            <div className="mx-auto h-full max-w-full overflow-hidden border-x bg-white" style={{ width: PHONE_WIDTH }} data-testid="focus-frame-box">{frame}</div>
          ) : fixed ? (
            <div
              className="absolute left-1/2 overflow-hidden rounded-sm border bg-white shadow-sm" data-testid="focus-frame-box"
              style={{ width: fixed.width * fit, height: fixed.height * fit, top: areaHeight / 2, transform: 'translate(-50%, -50%)' }}
            >{frame}</div>
          ) : scaled ? (
            <div className="overflow-hidden" style={{ width: area.width, height: areaHeight }} data-testid="focus-frame-box">{frame}</div>
          ) : (
            <div className="h-full" data-testid="focus-frame-box">{frame}</div>
          )}
          {meta && version !== latest && (
            <p className="absolute left-2 top-2 rounded-md bg-card/90 px-2 py-1 text-xs text-muted-foreground shadow">Older version: only {latest} can be changed.</p>
          )}
        </div>
        {!phone && (
          <ChatDock
            testId="focus-side" phone="none" storageKey={FOCUS_KEY} tabLabel="Chat and changes" tabCount={pins.filter((p) => p.status === 'approved' || p.status === 'proposed').length} openKey={openChat} messageCount={chatQ.data?.messages.length ?? 0} className="w-[26rem] shrink-0 border-l p-3"
            badges={contextBadges({ step: 'refine', screen: params.screen, state: params.state, element: picked?.click.label || picked?.click.selector })}
          >
            {panel}
          </ChatDock>
        )}
      </div>

      {phone && (
        <div
          className={cn('absolute inset-x-0 bottom-0 z-30 flex flex-col rounded-t-2xl border-t bg-background shadow-[var(--shadow-sheet)] transition-[height] motion-reduce:transition-none', sheet ? 'h-[70dvh]' : 'h-12')}
          data-testid="focus-sheet" data-open={sheet}
        >
          <button
            type="button" className="flex h-12 w-full shrink-0 items-center justify-center gap-2 text-sm font-medium" aria-expanded={sheet}
            data-testid="sheet-handle" onClick={() => setSheet((o) => !o)}
          >
            {sheet ? <ChevronDownIcon className="size-4" aria-hidden /> : <ChevronUpIcon className="size-4" aria-hidden />}
            <span data-testid="sheet-progress" className="inline-flex items-center gap-2">
              {building && !sheet ? <Loader2Icon className="size-4 animate-spin text-brand" aria-hidden /> : null}
              Chat and changes
            </span>
          </button>
          <p role="status" data-testid="sheet-status" className="sr-only">
            {building && !sheet ? (building.kind === 'apply' ? 'Applying changes…' : 'Building…') : ''}
          </p>
          {sheet && <div className="min-h-0 flex-1 px-3 pb-3">{panel}</div>}
        </div>
      )}

      {picked && (
        <InspectorBox
          click={picked.click} frame={picked.rect} docked={phone} busy={addPin.isPending || send.isPending} canRequest={editable}
          onAsk={ask} onRequest={request} onClose={() => setPicked(null)}
        />
      )}
    </div>
  )
}
