// Approve a screen: every state's thumbnail (360 px and desktop) first, so the person approves what they see. A single
// state can still be overridden as "not needed" (a reason, as the shot override has it).
import { useAutoFocus } from '@/hooks/use-mobile'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { shotUrl } from '@/lib/api/client'
import type { ScreenStatus } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

export function ApproveDialog({ number, option, version, screen, busy, onOverride, onApprove, onClose }: {
  number: number; option: string; version: string; screen: ScreenStatus; busy: boolean
  onOverride?: (screen: string, state: string, reason: string | null) => void
  onApprove: () => void; onClose: () => void
}) {
  const autoFocusOk = useAutoFocus()
  const repo = useRepoId()
  const [open, setOpen] = useState<string | null>(null)
  const [reason, setReason] = useState('')
  const url = (viewport: string, file: string) => shotUrl(repo, number, option, screen.version || version, viewport, 'light', file)
  const unshot = screen.states.filter((s) => !s.reached && !s.override)
  return (
    <Dialog open onOpenChange={(o) => { if (!o) onClose() }}>
      <DialogContent data-testid="approve-dialog" className="max-h-[92dvh] gap-3 overflow-x-hidden overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Approve {screen.screen}</DialogTitle>
          <DialogDescription>Approving covers every state below. The screen is frozen: reviewers skip it and Apply must not change it. Reopen it any time.</DialogDescription>
        </DialogHeader>
        <ul className="space-y-3">
          {screen.states.map((st) => {
            const name = st.state || 'Default'
            return (
              <li key={st.state || 'default'} data-testid="approve-state" className="space-y-1.5">
                <p className="text-sm font-medium">{name}{st.override && <span className="font-normal text-muted-foreground"> · no screenshot needed: {st.override}</span>}</p>
                {!st.override && !st.reached && <p className="text-xs text-muted-foreground">No screenshot of this state</p>}
                {!st.override && st.reached && (
                  <div className="flex gap-2">
                    <img src={url('360', st.file)} alt={`${screen.screen} ${name} at 360 px`} loading="lazy" className="h-40 w-auto min-w-0 rounded-md border bg-muted/30 object-contain" />
                    <img src={url('desktop', st.file)} alt={`${screen.screen} ${name} on desktop`} loading="lazy" className="h-40 w-auto min-w-0 flex-1 rounded-md border bg-muted/30 object-contain object-left" />
                  </div>
                )}
                {onOverride && !st.override && open !== name && (
                  <Button variant="ghost" size="sm" className="max-md:h-11" data-testid="state-not-needed" onClick={() => { setOpen(name); setReason('') }}>Not needed…</Button>
                )}
                {onOverride && open === name && (
                  <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); if (reason.trim()) { onOverride(screen.screen, st.state, reason.trim()); setOpen(null) } }}>
                    <Input value={reason} maxLength={200} aria-label={`Why ${name} needs no screenshot`} placeholder="Why no screenshot is needed" className="min-w-0 flex-1 max-md:h-11" autoFocus={autoFocusOk} onChange={(e) => setReason(e.target.value)} />
                    <Button type="submit" size="sm" className="max-md:h-11" disabled={busy || !reason.trim()}>Save</Button>
                    <Button type="button" variant="ghost" size="sm" className="max-md:h-11" onClick={() => setOpen(null)}>Cancel</Button>
                  </form>
                )}
                {st.override && onOverride && (
                  <Button variant="ghost" size="sm" className="max-md:h-11" onClick={() => onOverride(screen.screen, st.state, null)}>Undo</Button>
                )}
              </li>
            )
          })}
        </ul>
        {unshot.length > 0 && <p role="alert" className="text-xs text-status-fail-text">No screenshot of {unshot.map((s) => s.state || 'Default').join(', ')}: retake the screenshots or mark it not needed.</p>}
        <DialogFooter>
          <Button variant="outline" className="max-md:h-11" onClick={onClose}>Cancel</Button>
          <Button className="max-md:h-11" data-testid="approve-confirm" disabled={busy || unshot.length > 0} onClick={onApprove}>Approve {screen.screen}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
