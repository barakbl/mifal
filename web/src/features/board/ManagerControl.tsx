import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { PauseIcon, PlayIcon, Undo2Icon } from 'lucide-react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { api, qk } from '@/lib/api/client'
import type { ManagerEvent } from '@/lib/api/types'
import { useNow } from '@/lib/format-run'
import { repoPath, useRepoId } from '@/lib/repo'

/** How far back an automatic action still shows "Undo" in the toolbar. */
const RECENT_MS = 24 * 3600 * 1000

/** The newest action the manager applied by itself that can still be taken back (events come newest first). */
export function latestUndoable(events: ManagerEvent[], now: number): ManagerEvent | null {
  return (
    events.find(
      (e) => e.kind === 'action' && e.data.auto === true && e.data.undo?.undoable === true && !e.data.undone && now - Date.parse(e.at) < RECENT_MS,
    ) ?? null
  )
}

/** Where the status chip leads until the activity log exists (ticket #414): the manager's settings section. Switch to the log then. */
export const MANAGER_LOG_PATH = '/settings#manager'

/** "Manager: on · paused · 2 waiting": a part shows only when it is true (or the count is above zero). */
export function managerStatusText(paused: boolean, waiting: number): string {
  return ['Manager: on', paused ? 'paused' : null, waiting > 0 ? `${waiting} waiting` : null].filter(Boolean).join(' · ')
}

/** Pause (suggest-only) and Undo of the board manager (#412). Nothing shows while the manager is off. */
export function ManagerControl() {
  const repo = useRepoId()
  const qc = useQueryClient()
  const status = useQuery({ queryKey: qk.managerStatus(repo), queryFn: () => api.getManagerStatus(repo), retry: false, staleTime: 15_000 })
  const enabled = status.data?.enabled === true
  const events = useQuery({
    queryKey: qk.managerEvents(repo),
    queryFn: () => api.listManagerEvents(repo),
    enabled,
    retry: false,
    refetchInterval: 30_000,
  })
  const pause = useMutation({
    mutationFn: (paused: boolean) => api.setManagerPaused(repo, paused),
    onSuccess: (res) => {
      qc.setQueryData(qk.managerStatus(repo), res)
      toast.success(res.paused ? 'Manager paused: it only suggests' : 'Manager resumed')
    },
    onError: (e: Error) => toast.error('Could not change the manager', { description: e.message }),
  })
  const undo = useMutation({
    mutationFn: (id: number) => api.undoManagerEvent(repo, id),
    onSuccess: (res) => toast.success(res.message || 'Undone'),
    onError: (e: Error) => toast.error('Could not undo', { description: e.message }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: qk.managerEvents(repo) })
      void qc.invalidateQueries({ queryKey: ['repo', repo] })
      void qc.invalidateQueries({ queryKey: ['attention'] })
    },
  })
  const now = useNow(enabled, 60_000)
  const seen = useRef<Set<number> | null>(null)
  const undoNow = undo.mutate
  useEffect(() => {
    if (!events.data) return
    const fresh = events.data.filter((e) => latestUndoable([e], now) !== null)
    if (seen.current === null) {
      seen.current = new Set(fresh.map((e) => e.id)) // what was there at load is not news
      return
    }
    for (const e of fresh) {
      if (seen.current.has(e.id)) continue
      seen.current.add(e.id)
      // visible on touch screens too, where the toolbar tooltip never shows
      toast(e.text, { duration: 20_000, action: { label: 'Undo', onClick: () => undoNow(e.id) } })
    }
  }, [events.data, now, undoNow])
  if (!enabled) return null
  const paused = status.data?.paused === true
  const last = latestUndoable(events.data ?? [], now)
  const waiting = status.data?.waiting ?? 0
  return (
    <>
      <Link
        to={repoPath(repo, MANAGER_LOG_PATH)}
        data-testid="manager-status"
        title={managerStatusText(paused, waiting)}
        className="inline-flex h-8 max-w-[6.5rem] shrink-0 items-center whitespace-nowrap rounded-lg border px-2.5 text-xs font-medium text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 sm:max-w-none"
      >
        <span className="truncate">{managerStatusText(paused, waiting)}</span>
      </Link>
      {last && (
        <Tooltip>
          <TooltipTrigger
            render={
              <Button
                variant="outline"
                size="sm"
                data-testid="manager-undo"
                aria-label={`Undo: ${last.text}`}
                disabled={undo.isPending}
                onClick={() => undo.mutate(last.id)}
                className="h-8 compact-bar:px-0"
              />
            }
          >
            <Undo2Icon />
            <span className="compact-bar:sr-only">Undo</span>
          </TooltipTrigger>
          <TooltipContent>{last.text}</TooltipContent>
        </Tooltip>
      )}
      <Tooltip>
        <TooltipTrigger
          render={
            <Button
              variant={paused ? 'default' : 'outline'}
              size="sm"
              data-testid="manager-pause"
              aria-pressed={paused}
              aria-label="Pause manager"
              disabled={pause.isPending}
              onClick={() => pause.mutate(!paused)}
              className="h-8 compact-bar:px-0"
            />
          }
        >
          {paused ? <PlayIcon /> : <PauseIcon />}
          {/* one fixed name with aria-pressed: pressed = the manager is paused (the status chip says so too) */}
          <span className="compact-bar:sr-only">Pause manager</span>
        </TooltipTrigger>
        <TooltipContent>{paused ? 'The manager only suggests. Click to let it act again.' : 'Pause the manager: it only suggests until you resume it.'}</TooltipContent>
      </Tooltip>
    </>
  )
}
