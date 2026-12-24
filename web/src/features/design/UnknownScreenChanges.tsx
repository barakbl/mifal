// Open changes that are on no screen of the brief (a reviewer wrote a name that matches none, or two; #1412): shown above the
// cards of the Approve step, whatever the state of the screens, because no screen's approval hides them. Each can be given a
// screen. They never block approving a screen or Finish.
import { AlertTriangleIcon } from 'lucide-react'
import type { Pin } from '@/lib/api/types'

export function UnknownScreenChanges({ pins, choices, editable, busy, onChoose }: {
  pins: Pin[]; choices: string[]; editable: boolean; busy: boolean; onChoose: (pin: Pin, screen: string) => void
}) {
  if (pins.length === 0) return null
  return (
    <div data-testid="unknown-screen-changes" className="space-y-2 rounded-xl border border-status-warn/40 bg-status-warn/10 p-3">
      <p className="flex items-center gap-2 text-sm font-medium text-status-warn-text">
        <AlertTriangleIcon className="size-4 shrink-0" aria-hidden />
        {pins.length} open {pins.length === 1 ? 'change is' : 'changes are'} not on a known screen
      </p>
      <p className="text-xs text-muted-foreground">Approving a screen does not hide them. Choose the screen each one is about.</p>
      <ul className="space-y-2">
        {pins.map((p) => (
          <li key={p.id} data-testid="unknown-change" className="space-y-1.5 rounded-md bg-background/60 p-2 text-xs">
            <p className="line-clamp-3 break-words [overflow-wrap:anywhere]">{p.text || '(no comment)'}</p>
            <p className="break-words text-muted-foreground [overflow-wrap:anywhere]">Written as “{p.screen}”</p>
            {editable && choices.length > 0 && (
              <label className="grid gap-1 font-medium">
                Screen
                <select
                  data-testid={`unknown-choose-${p.id}`} value="" disabled={busy} onChange={(e) => e.target.value && onChoose(p, e.target.value)}
                  className="h-8 w-full min-w-0 rounded-lg border bg-background px-2 text-xs font-normal max-md:h-11 max-md:text-sm"
                >
                  <option value="">Choose the screen…</option>
                  {choices.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </label>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}
