// The box over a demo version: the states the screenshot pass could not reach in the live page (#664). It lists nothing
// before the shots were taken (or without Chromium), and each line has what the page showed instead.
import { useAutoFocus } from '@/hooks/use-mobile'
import { useState } from 'react'
import { TriangleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DisabledReason } from '@/components/hint'
import { Input } from '@/components/ui/input'
import type { DesignVersion } from '@/lib/api/types'

const nameOf = (m: { screen: string; state: string }) => (m.state ? `${m.screen} · ${m.state}` : m.screen)

export function UnreachedBox({
  meta, editable, busy, asking, onOverride, onAskDesigner, lockedWhy = null,
}: {
  meta: DesignVersion | undefined; editable: boolean; busy: boolean; asking: boolean
  onOverride: (screen: string, state: string, reason: string) => void; onAskDesigner: (names: string[]) => void
  /** why the demo cannot be changed now: the ask button is disabled and says it */
  lockedWhy?: string | null
}) {
  const autoFocusOk = useAutoFocus()
  const [open, setOpen] = useState<string | null>(null)
  const [reason, setReason] = useState('')
  const missing = meta?.shots_checked ? meta.unreached : []
  if (missing.length === 0) return null
  return (
    <div id="unreached" data-testid="version-warnings" className="scroll-mt-24 space-y-2 rounded-xl border border-status-warn/40 bg-status-warn/5 p-3 text-sm">
      <p className="flex items-center gap-2 font-medium" data-testid="unreached-title">
        <TriangleAlertIcon className="size-4 shrink-0" aria-hidden />
        {missing.length} state{missing.length === 1 ? '' : 's'} could not be reached in this demo
      </p>
      <ul className="space-y-2">
        {missing.map((m) => {
          const name = nameOf(m)
          return (
            <li key={name} data-testid="unreached-item" className="space-y-1.5 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <span className="min-w-0 flex-1 break-words font-medium">{name}</span>
                {editable && open !== name && (
                  <Button variant="outline" size="sm" className="max-md:h-11" data-testid="unreached-override-open" onClick={() => { setOpen(name); setReason('') }}>
                    Override with a reason
                  </Button>
                )}
              </div>
              {m.why && <p data-testid="unreached-why" className="break-words text-muted-foreground">{m.why}</p>}
              {editable && open === name && (
                <form
                  className="flex flex-wrap gap-2"
                  onSubmit={(e) => { e.preventDefault(); if (reason.trim()) { onOverride(m.screen, m.state, reason.trim()); setOpen(null) } }}
                >
                  <Input
                    value={reason} maxLength={200} aria-label={`Why ${name} needs no screenshot`} placeholder="Why no screenshot is needed"
                    className="min-w-0 flex-1 max-md:h-11" data-testid="unreached-reason" autoFocus={autoFocusOk} onChange={(e) => setReason(e.target.value)}
                  />
                  <Button type="submit" size="sm" className="max-md:h-11" data-testid="unreached-override-save" disabled={busy || !reason.trim()}>Override</Button>
                  <Button type="button" variant="ghost" size="sm" className="max-md:h-11" onClick={() => setOpen(null)}>Cancel</Button>
                </form>
              )}
            </li>
          )
        })}
      </ul>
      <DisabledReason reason={editable ? null : lockedWhy ?? 'This version cannot be changed now.'}>
        <Button variant="outline" size="sm" className="max-md:h-11" data-testid="unreached-ask" disabled={asking || !editable} onClick={() => onAskDesigner(missing.map(nameOf))}>
          Ask the Designer to fix the marks
        </Button>
      </DisabledReason>
    </div>
  )
}
