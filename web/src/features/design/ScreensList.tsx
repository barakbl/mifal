// The screens of the brief and where each stands (#612): not reviewed, has open items, approved (frozen) or not needed.
// "Approve" freezes a screen: reviewers skip it, Apply must not change it, and a later version that changes how it looks
// reopens it ("changed by v3: …"). The list is reusable: the studio page mounts it, and the focus view's picker can too.
import { useState } from 'react'
import { CheckCircle2Icon, CircleDashedIcon, CircleSlashIcon, ListTodoIcon, RotateCcwIcon } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { DisabledReason } from '@/components/hint'
import type { ScreenStatus, ScreenStatusName, ScreensState } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { ApproveDialog } from './ApproveDialog'
import { ReviewBadge } from './ReviewBadge'

const LABEL: Record<ScreenStatusName, { text: string; tone: string; icon: typeof CircleDashedIcon }> = {
  'not reviewed': { text: 'Not reviewed', tone: 'text-muted-foreground', icon: CircleDashedIcon },
  'has open items': { text: 'Has open items', tone: 'text-status-warn-text', icon: ListTodoIcon },
  approved: { text: 'Approved', tone: 'text-status-ok-text', icon: CheckCircle2Icon },
  'not needed': { text: 'Not needed', tone: 'text-muted-foreground', icon: CircleSlashIcon },
}

export function ScreensList({
  number, option, version, state, loading, editable, busy, lockedReason, onApprove, onReopen, onOverride,
}: {
  number: number; option: string
  /** the latest version: the thumbnails of a screen that is not approved come from it */
  version: string
  state: ScreensState | undefined; loading: boolean
  /** the design is open and no job runs */
  editable: boolean; busy: boolean
  /** why `editable` is false, shown when a disabled button is tapped */
  lockedReason?: string | null
  onApprove: (screen: string) => void; onReopen: (screen: string) => void
  onOverride?: (screen: string, state: string, reason: string | null) => void
}) {
  const [askingName, setAskingName] = useState<string | null>(null)
  const screens = state?.screens ?? []
  // look the screen up on each render: an override refreshes the query and must unblock Approve
  const asking: ScreenStatus | null = askingName ? screens.find((x) => x.screen === askingName && x.status !== 'approved' && x.status !== 'not needed') ?? null : null
  if (loading && !state) return <div className="h-10 animate-pulse rounded-lg bg-muted/50" aria-busy="true" />
  if (screens.length === 0) return null
  const approved = screens.filter((s) => s.status === 'approved' || s.status === 'not needed').length
  return (
    <div data-testid="screens-list" className="space-y-2 border-b pb-3">
      <p className="text-xs font-medium text-muted-foreground">
        Screens · <span data-testid="screens-count">{approved} of {screens.length} approved</span>
      </p>
      <ul className="space-y-1.5">
        {screens.map((s) => {
          const l = LABEL[s.status]
          const Icon = l.icon
          return (
            <li key={s.screen} data-testid="screen-row" data-status={s.status} className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
              <span data-testid="screen-name" className="min-w-0 flex-1 basis-40 font-medium [overflow-wrap:anywhere]">{s.screen}</span>
              <span data-testid="screen-actions" className="flex min-w-0 max-w-full flex-wrap items-center gap-x-2 gap-y-1">
              <Badge variant="outline" data-testid="screen-status" className={cn('gap-1', l.tone)}><Icon className="size-3" aria-hidden /> {l.text}</Badge>
              <ReviewBadge review={s.review} />
              {s.status === 'approved' ? (
                <DisabledReason reason={!editable ? lockedReason : busy ? 'Saving the last change…' : null}>
                  <Button variant="ghost" size="sm" className="max-md:h-11" data-testid="screen-reopen" disabled={!editable || busy} onClick={() => onReopen(s.screen)}>
                    <RotateCcwIcon /> Reopen
                  </Button>
                </DisabledReason>
              ) : s.status !== 'not needed' ? (
                <DisabledReason reason={!editable ? lockedReason : busy ? 'Saving the last change…' : null}>
                  <Button variant="outline" size="sm" className="max-md:h-11" data-testid="screen-approve" disabled={!editable || busy} onClick={() => setAskingName(s.screen)}>
                    Approve…
                  </Button>
                </DisabledReason>
              ) : null}
              </span>
              {(s.reason || s.open_items > 0) && s.status !== 'approved' && (
                <p data-testid="screen-reason" className="basis-full break-words text-xs text-muted-foreground [overflow-wrap:anywhere]">
                  {s.reason || `${s.open_items} open item${s.open_items === 1 ? '' : 's'} on the list`}
                </p>
              )}
              {s.status === 'approved' && <p className="basis-full text-xs text-muted-foreground">Frozen since {s.version}: reviewers skip it and Apply leaves it alone.</p>}
            </li>
          )
        })}
      </ul>
      {asking && (
        <ApproveDialog
          number={number} option={option} version={version} screen={asking} busy={busy} onOverride={onOverride}
          onClose={() => setAskingName(null)} onApprove={() => { onApprove(asking.screen); setAskingName(null) }}
        />
      )}
    </div>
  )
}
