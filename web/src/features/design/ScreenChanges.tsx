// The open changes of one screen, on its Approve card: each can be rejected with a one-line reason or shown in Refine, so a
// person can look at what is left before approving the screen anyway (which leaves them out).
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import type { Pin } from '@/lib/api/types'
import { validReason } from './pins'

function Row({ pin, editable, busy, onReject, onShow }: {
  pin: Pin; editable: boolean; busy: boolean; onReject: (reason: string) => void; onShow: () => void
}) {
  const [rejecting, setRejecting] = useState(false)
  const [reason, setReason] = useState('')
  const ok = validReason(reason)
  const submit = () => { if (ok) { onReject(reason.trim()); setRejecting(false); setReason('') } }
  return (
    <li data-testid="card-change" className="space-y-1.5 rounded-md bg-muted/40 p-2 text-xs">
      <p className="line-clamp-2 break-words [overflow-wrap:anywhere]">{pin.text || '(no comment)'}</p>
      {rejecting ? (
        <div className="space-y-1.5">
          <label htmlFor={`rej-${pin.id}`} className="font-medium">Why reject it? (one line)</label>
          <Input
            id={`rej-${pin.id}`} data-testid="card-change-reason" value={reason} maxLength={200} className="max-md:h-11"
            onChange={(e) => setReason(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') submit() }}
          />
          <div className="flex justify-end gap-2">
            <Button variant="ghost" size="sm" className="max-md:h-11" onClick={() => setRejecting(false)}>Cancel</Button>
            <Button size="sm" className="max-md:h-11" data-testid="card-change-reject-confirm" disabled={!ok || busy} onClick={submit}>Reject</Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          {editable && <Button variant="outline" size="sm" className="max-md:h-11" data-testid="card-change-reject" disabled={busy} onClick={() => setRejecting(true)}>Reject</Button>}
          <Button variant="ghost" size="sm" className="max-md:h-11" data-testid="card-change-show" onClick={onShow}>Show</Button>
        </div>
      )}
    </li>
  )
}

export function ScreenChanges({ count, pins, editable, busy, onReject, onShow }: {
  /** how many changes are open on the screen (the server's count: the list below may not be loaded) */
  count: number; pins: Pin[]; editable: boolean; busy: boolean
  onReject: (pin: Pin, reason: string) => void; onShow: (pin: Pin) => void
}) {
  const n = Math.max(count, pins.length)
  return (
    <div data-testid="card-open-changes" className="space-y-1.5">
      <p className="text-xs font-medium text-status-warn-text">{n} open {n === 1 ? 'change' : 'changes'}</p>
      {pins.length > 0 && (
        <ul className="space-y-1.5">
          {pins.map((p) => <Row key={p.id} pin={p} editable={editable} busy={busy} onReject={(r) => onReject(p, r)} onShow={() => onShow(p)} />)}
        </ul>
      )}
    </div>
  )
}
