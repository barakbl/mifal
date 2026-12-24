// Approving a screen that still has open changes (#1413): the full list of what will be dropped, the owner's own changes
// first, and a clear choice: drop them, carry them to the build tickets, or cancel. The ids sent are exactly those listed.
import { useEffect } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Loader2Icon } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { DisabledReason } from '@/components/hint'
import { qk } from '@/lib/api/client'
import type { Pin } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'
import { sameScreen } from './approveModel'
import { dropOrder, SOURCE_LABEL } from './pins'

export interface DropScreen { screen: string; openItems: number }
/** screen → the ids of its open changes the owner saw */
export type DropLists = Record<string, string[]>

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`
const isOpen = (p: Pin) => p.status === 'proposed' || p.status === 'approved'

export function DropDialog({ number, open, onOpenChange, screens, pins, moved, busy, onConfirm }: {
  number: number
  open: boolean; onOpenChange: (o: boolean) => void
  /** the screens to approve that have open changes, with the server's count of them */
  screens: DropScreen[]
  /** every change of the option (the open ones of these screens are listed) */
  pins: Pin[]
  /** the last try was refused because the list changed */
  moved: boolean
  busy: boolean
  onConfirm: (mode: 'drop' | 'carry', lists: DropLists) => void
}) {
  const groups = screens.map((s) => ({ ...s, pins: dropOrder(pins.filter((p) => isOpen(p) && sameScreen(p.screen ?? '', s.screen))) }))
  const total = groups.reduce((n, g) => n + g.pins.length, 0)
  // the list on the page must be the server's: a different count means it is still loading or is out of date
  const stale = groups.some((g) => g.pins.length !== g.openItems)
  // the changes list is not polled: when it is behind the server's count, load it again (keyed on the counts, so no loop)
  const repo = useRepoId()
  const qc = useQueryClient()
  const shown = groups.map((g) => g.pins.length).join(',')
  const server = groups.map((g) => g.openItems).join(',')
  useEffect(() => {
    if (open && stale) void qc.invalidateQueries({ queryKey: qk.design(repo, number) })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, stale, shown, server])
  const lists: DropLists = Object.fromEntries(groups.map((g) => [g.screen, g.pins.map((p) => p.id)]))
  const why = stale ? 'The list is loading or changed. Look at it again.' : busy ? 'Saving the last change…' : total === 0 ? 'Nothing to drop.' : null
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent data-testid="drop-dialog" className="max-h-[90dvh] grid-rows-[auto_minmax(0,1fr)_auto] sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>{plural(total, 'change is', 'changes are')} still open</DialogTitle>
          <DialogDescription>
            Approving {screens.length === 1 ? 'this screen' : 'these screens'} freezes {screens.length === 1 ? 'it' : 'them'}. Drop the changes
            below (they are not built, and the brief says you left them as they are), or carry them to dev (they go to the build tickets).
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 space-y-3 overflow-y-auto">
          {moved && <p role="alert" data-testid="drop-moved" className="rounded-md bg-status-warn/10 px-3 py-2 text-sm">The list changed. Look again.</p>}
          {groups.map((g) => (
            <section key={g.screen} data-testid="drop-screen" aria-label={g.screen} className="space-y-1.5">
              <p className="break-words text-sm font-medium [overflow-wrap:anywhere]">{g.screen} · {plural(g.pins.length, 'change', 'changes')}</p>
              <ul className="space-y-1.5">
                {g.pins.map((p) => (
                  <li key={p.id} data-testid="drop-change" className="space-y-1 rounded-md bg-muted/40 p-2 text-sm">
                    <p className="break-words [overflow-wrap:anywhere]">{p.text || '(no comment)'}</p>
                    <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground">
                      <span data-testid="drop-source">Asked by {SOURCE_LABEL[p.source]}</span>
                      {p.status === 'approved' && <Badge variant="outline" data-testid="drop-approved" className="text-status-ok-text">Approved</Badge>}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
        <DialogFooter className="max-md:flex-col">
          <Button variant="ghost" className="max-md:h-11" data-testid="drop-cancel" onClick={() => onOpenChange(false)}>Cancel</Button>
          <DisabledReason reason={why}>
            <Button variant="outline" className="max-md:h-11" data-testid="drop-carry" disabled={why !== null} onClick={() => onConfirm('carry', lists)}>
              Carry to dev
            </Button>
          </DisabledReason>
          <DisabledReason reason={why}>
            <Button className="max-md:h-11" data-testid="drop-confirm" disabled={why !== null} onClick={() => onConfirm('drop', lists)}>
              {busy && <Loader2Icon className="animate-spin" />} Approve and drop {plural(total, 'change', 'changes')}
            </Button>
          </DisabledReason>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
