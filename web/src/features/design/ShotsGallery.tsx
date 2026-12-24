// The screenshots of one demo version: every screen x state, at 360 px, an open iPhone (light only) and desktop, in light and dark. A grid with
// viewport and theme toggles, a lightbox for the full image, "not reached" badges and a Retake button.
import { Hint } from '@/components/hint'
import { useMemo, useState } from 'react'
import { CameraIcon, CircleAlertIcon, ImageOffIcon, Loader2Icon, RefreshCwIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { shotUrl } from '@/lib/api/client'
import type { Shot, ShotsState, ShotTheme, ShotViewport } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

export const VIEWPORT_LABEL: Record<ShotViewport, string> = { '360': '360 px', 'iphone-open': 'iPhone open', desktop: 'Desktop' }
export const THEME_LABEL: Record<ShotTheme, string> = { light: 'Light', dark: 'Dark' }

/** "Main screen · Empty" */
export const shotTitle = (s: Pick<Shot, 'screen' | 'state'>) => (s.state ? `${s.screen} · ${s.state}` : s.screen)

/** The shots of one viewport and theme, in the order the brief lists them. */
export function pickShots(shots: Shot[], viewport: ShotViewport, theme: ShotTheme): Shot[] {
  return shots.filter((s) => s.viewport === viewport && s.theme === theme)
}

function Segmented<T extends string>({ label, value, options, onChange }: {
  label: string; value: T; options: Record<T, string>; onChange: (v: T) => void
}) {
  return (
    <div role="group" aria-label={label} className="inline-flex rounded-lg border bg-background p-0.5">
      {(Object.keys(options) as T[]).map((k) => (
        <Button
          key={k} size="sm" variant={k === value ? 'secondary' : 'ghost'} aria-pressed={k === value} data-testid={`shots-${label.toLowerCase()}-${k}`}
          className="max-md:h-11" onClick={() => onChange(k)}
        >
          {options[k]}
        </Button>
      ))}
    </div>
  )
}

export function ShotsGallery({ number, option, version, state, loading, canTake, taking, onTake }: {
  number: number; option: string; version: string
  state: ShotsState | undefined; loading: boolean
  /** the person may (re)take the shots: the design is open and no review is running */
  canTake: boolean; taking: boolean; onTake: () => void
}) {
  const repo = useRepoId()
  const [viewport, setViewport] = useState<ShotViewport>('360')
  const [theme, setTheme] = useState<ShotTheme>('light')
  const [open, setOpen] = useState<Shot | null>(null)
  const status = state?.status ?? 'none'
  // the open iPhone is shot in light only (dark has the same layout): Dark shows its light shots, and says so
  const lightOnly = viewport === 'iphone-open'
  const shots = useMemo(() => pickShots(state?.shots ?? [], viewport, lightOnly ? 'light' : theme), [state?.shots, viewport, theme, lightOnly])
  const missingSize = lightOnly && shots.length === 0 && (state?.shots ?? []).length > 0
  const unreached = (state?.shots ?? []).filter((s) => !s.reached && s.viewport === '360' && s.theme === 'light').length
  const url = (s: Shot) => shotUrl(repo, number, option, version, s.viewport, s.theme, s.file)

  if (loading && !state) return <div className="h-40 animate-pulse rounded-xl bg-muted/40" aria-busy="true" data-testid="shots-loading" />
  if (status === 'running') {
    return (
      <div role="status" data-testid="shots-running" className="flex items-center gap-2.5 rounded-xl border bg-card p-4 text-sm">
        <Loader2Icon className="size-4 shrink-0 animate-spin text-brand" aria-hidden /> Taking screenshots of every screen and state…
      </div>
    )
  }
  if (status === 'none') {
    return (
      <div data-testid="shots-none" className="grid min-h-[16rem] place-items-center rounded-xl border border-dashed bg-muted/30 p-6 text-center">
        <div className="max-w-sm space-y-2">
          <CameraIcon className="mx-auto size-6 text-muted-foreground" aria-hidden />
          <p className="text-sm font-medium">No screenshots yet</p>
          <p className="text-sm text-muted-foreground">Every screen and state of the brief at 360 px, on an open iPhone (light only) and on desktop, in light and dark. A review takes them too.</p>
          {canTake && (
            <Button className="max-md:h-11" data-testid="shots-take" disabled={taking} onClick={onTake}><CameraIcon /> Take screenshots</Button>
          )}
        </div>
      </div>
    )
  }
  if (status === 'unavailable' || status === 'failed') {
    return (
      <div role="alert" data-testid={`shots-${status}`} className="flex flex-wrap items-start gap-3 rounded-xl border border-status-fail-text/30 p-4 text-sm text-status-fail-text">
        <ImageOffIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="font-medium">{status === 'unavailable' ? 'Screenshots are not available here' : 'The screenshots failed'}</p>
          <p className="break-words text-xs">{state?.error}</p>
        </div>
        {canTake && <Button variant="outline" size="sm" className="max-md:h-11" data-testid="shots-retake" disabled={taking} onClick={onTake}><RefreshCwIcon /> Try again</Button>}
      </div>
    )
  }
  return (
    <section aria-label="Screenshots" data-testid="shots-gallery" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented label="Viewport" value={viewport} options={VIEWPORT_LABEL} onChange={setViewport} />
        <Segmented label="Theme" value={theme} options={THEME_LABEL} onChange={setTheme} />
        <span className="text-xs text-muted-foreground tabular-nums" data-testid="shots-count">{shots.length} {shots.length === 1 ? 'shot' : 'shots'}</span>
        {canTake && (
          <Button variant="outline" size="sm" className="ml-auto max-md:h-11" data-testid="shots-retake" disabled={taking} onClick={onTake}>
            <RefreshCwIcon /> Retake
          </Button>
        )}
      </div>
      {lightOnly && theme === 'dark' && (
        <p data-testid="shots-light-only-note" className="text-xs text-muted-foreground">Light only: the open iPhone has the same layout in dark, so it is not shot twice.</p>
      )}
      {missingSize && (
        <p data-testid="shots-size-missing" className="text-xs text-muted-foreground">
          This version has no iPhone open shots: it was shot before that size existed.{canTake ? ' Retake to add them.' : ''}
        </p>
      )}
      {unreached > 0 && (
        <p data-testid="shots-unreached-note" className="flex items-start gap-2 text-xs text-status-warn-text">
          <CircleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden />
          {unreached} {unreached === 1 ? 'screen or state was' : 'screens or states were'} not shown by the demo from its link. Ask for it in a change request, then retake.
        </p>
      )}
      <ul className={cn('grid gap-3', viewport === '360' ? 'grid-cols-1 sm:grid-cols-2 lg:grid-cols-3' : 'grid-cols-1 lg:grid-cols-2')}>
        {shots.map((s) => (
          <li key={s.file} data-testid="shot" className="overflow-hidden rounded-xl border bg-card">
            <button
              type="button" onClick={() => setOpen(s)} aria-label={`Open ${shotTitle(s)}, ${VIEWPORT_LABEL[s.viewport]}, ${THEME_LABEL[s.theme]}`}
              className={cn('block max-h-96 w-full overflow-hidden bg-muted/30 ', s.viewport === '360' ? 'aspect-[9/16]' : 'aspect-[4/3]')}
            >
              <img
                src={url(s)} alt={`${shotTitle(s)} at ${VIEWPORT_LABEL[s.viewport]}, ${THEME_LABEL[s.theme].toLowerCase()} theme`} loading="lazy"
                className="mx-auto block w-full object-cover object-top"
              />
            </button>
            <div className="flex flex-wrap items-center gap-2 p-2.5 text-sm">
              <Hint text={shotTitle(s)} className="min-w-0 flex-1"><span className="min-w-0 flex-1 truncate font-medium">{shotTitle(s)}</span></Hint>
              {!s.reached && (
                <span data-testid="shot-unreached" className="rounded-full bg-status-warn/15 px-2 py-0.5 text-xs font-medium text-status-warn-text">Unreachable</span>
              )}
            </div>
          </li>
        ))}
      </ul>
      {state?.made_at && <p className="text-xs text-muted-foreground">Taken {new Date(state.made_at).toLocaleString()}</p>}
      <Dialog open={open !== null} onOpenChange={(o) => { if (!o) setOpen(null) }}>
        <DialogContent data-testid="shot-lightbox" className="max-h-[92dvh] max-w-[min(96vw,72rem)] overflow-auto sm:max-w-[min(96vw,72rem)]">
          {open && (
            <>
              <DialogHeader>
                <DialogTitle>{shotTitle(open)}</DialogTitle>
                <DialogDescription>{VIEWPORT_LABEL[open.viewport]} · {THEME_LABEL[open.theme]}{open.reached ? '' : ' · the demo did not show this from its link'}</DialogDescription>
              </DialogHeader>
              <img src={url(open)} alt={`${shotTitle(open)} at ${VIEWPORT_LABEL[open.viewport]}, ${THEME_LABEL[open.theme].toLowerCase()} theme`} className="mx-auto block max-w-full rounded-lg border" />
            </>
          )}
        </DialogContent>
      </Dialog>
    </section>
  )
}
