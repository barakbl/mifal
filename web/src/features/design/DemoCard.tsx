// The demo of the Refine step (#948): its bar (screen, state, version, Inspect, full screen) over the sandboxed frame, or "The demo
// did not load" with what to do about it. Clicking in the demo while Inspect is on is handled by the page (useDemoBridge).
import type { Ref } from 'react'
import { Link } from 'react-router'
import { CircleAlertIcon, ExpandIcon, MousePointerClickIcon, RefreshCwIcon, RotateCcwIcon, SparklesIcon, UploadIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { DesignVersion } from '@/lib/api/types'
import { DemoFrame } from './DemoFrame'
import { versionLabel, VERSION_SELECT_CLASS } from './versions'
import type { ScreenState } from './pins'

export function DemoCard({
  number, option, version, versions, metas, hash, screens, sel, onSel, inspect, canInspect, onInspect, loads, fullHref,
  previous, restoring, asking, onPublish, onReload, onRestore, onAskFix, onVersion, frameRef, onLoad,
}: {
  number: number; option: string; version: string; versions: string[]; metas: DesignVersion[]; hash: string
  screens: ScreenState[]; sel: ScreenState | null; onSel: (s: ScreenState) => void
  inspect: boolean; canInspect: boolean; onInspect: (on: boolean) => void
  /** false: the page of the version did not open */
  loads: boolean | undefined
  fullHref: string
  /** the version before this one: "Restore v2" */
  previous: string | null; restoring: boolean; asking: boolean
  /** open the Publish dialog (the version shown is its default) */
  onPublish: () => void
  onReload: () => void; onRestore: (v: string) => void; onAskFix: () => void; onVersion: (v: string) => void
  frameRef: Ref<HTMLIFrameElement>; onLoad: () => void
}) {
  const names = [...new Set(screens.map((s) => s.screen))]
  const states = screens.filter((s) => s.screen === (sel?.screen ?? names[0])).map((s) => s.state).filter(Boolean)
  const failed = loads === false
  return (
    <section aria-label="Demo" id="demo-frame" data-testid="demo-card" className="min-w-0 overflow-hidden rounded-xl border bg-card">
      <div className="flex flex-wrap items-center gap-2 border-b p-2">
        {names.length > 1 && (
          <select
            aria-label="Screen" data-testid="demo-screen" value={sel?.screen ?? names[0]} className={VERSION_SELECT_CLASS}
            onChange={(e) => onSel({ screen: e.target.value, state: screens.find((s) => s.screen === e.target.value)?.state ?? '' })}
          >
            {names.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        )}
        {states.length > 1 && (
          <select
            aria-label="State" data-testid="demo-state" value={sel?.state ?? ''} className={VERSION_SELECT_CLASS}
            onChange={(e) => onSel({ screen: sel?.screen ?? names[0], state: e.target.value })}
          >
            {states.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        )}
        <select aria-label="Version" data-testid="version-select" value={version} onChange={(e) => onVersion(e.target.value)} className={`${VERSION_SELECT_CLASS} ml-auto`}>
          {versions.map((v) => {
            const m = metas.find((x) => x.id === v)
            return <option key={v} value={v}>{m ? versionLabel(m) : v}</option>
          })}
        </select>
        <Button
          size="sm" variant={inspect ? 'default' : 'outline'} className="max-md:h-11" data-testid="inspect-toggle" aria-pressed={inspect}
          disabled={!canInspect || failed} onClick={() => onInspect(!inspect)}
        >
          <MousePointerClickIcon /> Inspect
        </Button>
        <Button size="sm" variant="outline" className="max-md:h-11" data-testid="publish-open" disabled={failed} onClick={onPublish}>
          <UploadIcon /> Publish
        </Button>
        <Button
          variant="outline" size="icon" className="size-8 max-md:size-11" aria-label="Open the focus view"
          data-testid="open-focus" nativeButton={false} render={<Link to={fullHref} target="_blank" rel="noopener" />}
        >
          <ExpandIcon />
        </Button>
      </div>
      {failed ? (
        <div role="alert" data-testid="demo-error" className="grid min-h-[16rem] place-items-center p-6 text-center">
          <div className="max-w-md space-y-3">
            <CircleAlertIcon className="mx-auto size-6 text-status-fail-text" aria-hidden />
            <h2 className="text-base font-semibold">The demo did not load</h2>
            <p className="text-sm text-muted-foreground">{version} did not open. Your changes list and versions are safe.</p>
            <div className="flex flex-wrap justify-center gap-2">
              <Button variant="outline" size="sm" className="max-md:h-11" data-testid="demo-reload" onClick={onReload}><RefreshCwIcon /> Reload</Button>
              {previous && (
                <Button variant="outline" size="sm" className="max-md:h-11" data-testid="demo-restore" disabled={restoring} onClick={() => onRestore(previous)}>
                  <RotateCcwIcon /> Restore {previous}
                </Button>
              )}
              <Button size="sm" className="max-md:h-11" data-testid="demo-ask-fix" disabled={asking} onClick={onAskFix}><SparklesIcon /> Ask the designer to fix it</Button>
            </div>
          </div>
        </div>
      ) : (
        <DemoFrame number={number} option={option} version={version} hash={hash} className="h-[60dvh]" frameRef={frameRef} onLoad={onLoad} />
      )}
    </section>
  )
}
