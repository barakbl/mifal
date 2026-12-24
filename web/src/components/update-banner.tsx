import { useCallback, useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronDownIcon, CircleAlertIcon, DownloadIcon, LoaderCircleIcon, RefreshCwIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { api, qk } from '@/lib/api/client'
import type { UpdateState } from '@/lib/api/types'
import { cn } from '@/lib/utils'

/** poll while applying; give up waiting for the new server after the timeout (tests shorten these) */
export const restartTiming = { pollMs: 1000, timeoutMs: 60_000 }

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`

function waitingParts(s: UpdateState): string {
  const parts: string[] = []
  // the step count is always shown, unless only merges are waiting
  if (s.running > 0 || !s.merging) parts.push(plural(s.running, 'running step'))
  if (s.merging > 0) parts.push(plural(s.merging, 'PR merge'))
  return parts.join(' and ')
}

/** What the banner shows for a state; `null` = nothing (up to date, unavailable, or self-update off). */
export function bannerModel(s: UpdateState): { tone: 'info' | 'warn' | 'fail'; title: string; detail?: string } | null {
  switch (s.status) {
    case 'available':
      return { tone: 'info', title: `mifal update available: ${plural(s.behind, 'commit')}`, detail: s.needs_restart ? 'The server restarts when it is idle.' : undefined }
    case 'blocked':
      return { tone: 'warn', title: `mifal update available: ${plural(s.behind, 'commit')}`, detail: `Not updating: ${s.reason ?? 'blocked'}` }
    case 'waiting':
      return { tone: 'info', title: `update waits for ${waitingParts(s)}`, detail: 'Runs pause at their next step and continue after the restart.' }
    case 'applying':
      return { tone: 'info', title: `Updating mifal${s.step ? `: ${s.step}` : ''}…`, detail: s.step === 'restarting' ? 'This page reloads by itself when the new version is up.' : undefined }
    case 'failed':
      return { tone: 'fail', title: 'mifal update failed', detail: s.error ?? undefined }
    case 'done':
      return s.needs_reload ? { tone: 'info', title: 'mifal updated', detail: 'Reload the page to get the new UI.' } : null
    default:
      return null
  }
}

/** Publishes the banner's height as `--banner-h`, for pages that fill the window (the board). 0 when it is gone. */
function useBannerHeight() {
  return useCallback((el: HTMLDivElement | null) => {
    if (!el) return
    const root = document.documentElement
    const set = () => root.style.setProperty('--banner-h', `${el.offsetHeight}px`)
    set()
    const ro = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(set)
    ro?.observe(el)
    return () => {
      ro?.disconnect()
      root.style.removeProperty('--banner-h')
    }
  }, [])
}

export function UpdateBanner() {
  const bannerRef = useBannerHeight()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  // while applying, poll: the event stream dies with the server, so this is how we notice the new one is up
  const { data } = useQuery({
    queryKey: qk.update, queryFn: api.getUpdate, staleTime: 30_000, retry: false,
    refetchInterval: (q) => (q.state.data?.status === 'applying' ? restartTiming.pollMs : false),
  })
  // the server restarted under us: a new boot_id means the new version is live, so load its UI
  const restarting = useRef(false)
  const bootId = useRef<string | null>(null)
  const [restarted, setRestarted] = useState(false)
  const [stalled, setStalled] = useState(false)
  useEffect(() => {
    if (!data) return
    if (data.boot_id) {
      if (bootId.current && data.boot_id !== bootId.current) {
        bootId.current = data.boot_id
        window.location.reload()
        return
      }
      bootId.current = data.boot_id
    }
    if (data.status === 'applying' && data.step === 'restarting') restarting.current = true
    else if (restarting.current && data.status !== 'applying') setRestarted(true)
  }, [data])
  // the new server did not come back in time: fall back to a manual reload
  const applying = data?.status === 'applying' && data.step === 'restarting'
  useEffect(() => {
    if (!applying) return
    const t = setTimeout(() => setStalled(true), restartTiming.timeoutMs)
    return () => { clearTimeout(t); setStalled(false) }
  }, [applying])
  const apply = useMutation({
    mutationFn: (force: boolean) => api.applyUpdate(force),
    onSuccess: (s) => qc.setQueryData(qk.update, s),
    onError: (e: Error) => toast.error('Could not start the update', { description: e.message }),
  })
  if (!data) return null
  const model = restarted
    ? { tone: 'info' as const, title: 'mifal restarted', detail: 'Reload the page to get the new UI.' }
    : stalled
      ? { tone: 'warn' as const, title: 'mifal is taking long to restart', detail: 'Reload the page once the server is back.' }
      : bannerModel(data)
  if (!model) return null
  const reload = restarted || stalled || (data.status === 'done' && data.needs_reload)
  const busy = apply.isPending || data.status === 'applying'
  return (
    <div
      ref={bannerRef}
      data-testid="update-banner"
      role={model.tone === 'fail' ? 'alert' : 'status'}
      className={cn(
        'border-b px-4 py-2 pt-[calc(0.5rem+var(--safe-top))] text-sm sm:px-6',
        model.tone === 'info' && 'bg-brand/10',
        model.tone === 'warn' && 'bg-status-warn/10',
        model.tone === 'fail' && 'bg-status-fail/10',
      )}
    >
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-3 gap-y-2">
        <span className="shrink-0">
          {model.tone === 'fail' || stalled ? <CircleAlertIcon className="size-4 text-status-fail-text" /> : busy ? <LoaderCircleIcon className="size-4 animate-spin motion-reduce:animate-none" /> : <DownloadIcon className="size-4 text-brand" />}
        </span>
        <div className="min-w-0 flex-1 basis-56">
          <p className="font-medium" data-testid="update-title">{model.title}</p>
          {model.detail && <p className="break-words text-muted-foreground" data-testid="update-detail">{model.detail}</p>}
          {data.command && <code className="mt-1 block overflow-x-auto rounded bg-muted px-2 py-1 text-xs">{data.command}</code>}
          {open && data.commits.length > 0 && (
            <ul className="mt-1 grid gap-0.5 text-muted-foreground" data-testid="update-commits">
              {data.commits.map((c) => (
                <li key={c.sha} className="min-w-0 truncate"><code className="mr-1.5 text-xs">{c.sha}</code>{c.subject}</li>
              ))}
            </ul>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {data.commits.length > 0 && (data.status === 'available' || data.status === 'blocked') && (
            <Button size="sm" variant="ghost" className="max-md:h-9" aria-expanded={open} onClick={() => setOpen((o) => !o)} data-testid="update-toggle">
              Changes <ChevronDownIcon className={cn('transition-transform', open && 'rotate-180')} />
            </Button>
          )}
          {data.status === 'available' && (
            <Button size="sm" className="max-md:h-9" disabled={busy} onClick={() => apply.mutate(false)} data-testid="update-apply">
              {data.needs_restart ? 'Update & restart' : 'Update'}
            </Button>
          )}
          {data.status === 'failed' && (
            <Button size="sm" variant="outline" className="max-md:h-9" disabled={busy} onClick={() => apply.mutate(false)} data-testid="update-retry">Try again</Button>
          )}
          {data.status === 'waiting' && (
            <Button size="sm" variant="outline" className="max-md:h-9" disabled={apply.isPending} onClick={() => apply.mutate(true)} data-testid="update-now">
              Update now
            </Button>
          )}
          {reload && (
            <Button size="sm" className="max-md:h-9" onClick={() => window.location.reload()} data-testid="update-reload">
              <RefreshCwIcon /> Reload
            </Button>
          )}
        </div>
      </div>
    </div>
  )
}
