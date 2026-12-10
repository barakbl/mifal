// The focus view's panel: the chat and the changes list in two tabs, with the "Apply changes" button and its progress. A side
// panel on a desktop, the content of a bottom sheet on a phone.
import { SparklesIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { formatCost } from '@/lib/format-run'
import { rovingTabs } from './roving'
import { APPLY_CAP_USD } from './versions'
import { applyLabel } from './pins'

export type PanelTab = 'chat' | 'changes'

export function ApplyBox({ approved, briefChanged, canApply, applying, hint, onApply }: {
  approved: number; briefChanged: boolean; canApply: boolean; applying: boolean; hint: string; onApply: () => void
}) {
  return (
    <div className="space-y-1.5 rounded-xl border bg-card p-3.5">
      <Button className="w-full max-md:h-11" data-testid="apply-changes" disabled={!canApply || applying} onClick={onApply}>
        <SparklesIcon /> {applyLabel(approved, briefChanged)}
      </Button>
      <p className="text-xs text-muted-foreground" data-testid="apply-hint">{hint}</p>
    </div>
  )
}

/** Why Apply is (not) possible: the same wording as the budget, version and pick rules of the studio. */
export function applyHint(o: {
  paused: boolean; archived: boolean; needsPick: boolean; editable: boolean; isLatest: boolean; latest: string; version: string
  hasWork: boolean; briefChanged: boolean; approved: number
}): string {
  return o.paused ? 'The run budget is used up. Raise it to go on.'
    : o.archived ? 'This option is from an earlier round: you can view it, not change it.'
    : o.needsPick ? 'Pick this option to change it.'
    : !o.editable ? (o.isLatest ? 'A job is running.' : `Only ${o.latest} can be changed. Restore ${o.version} to start from it.`)
    : !o.hasWork ? 'Approve changes on the list, then apply them together.'
    : `Writes ${o.briefChanged && !o.approved ? 'the brief edit' : 'the approved changes'} into a new version. Up to ${formatCost(APPLY_CAP_USD)}.`
}

export function FocusPanel({ tab, onTab, changesCount, chat, changes, working, className }: {
  tab: PanelTab; onTab: (t: PanelTab) => void; changesCount: number
  chat: ReactNode; changes: ReactNode; working?: ReactNode; className?: string
}) {
  const tabs = rovingTabs(['chat', 'changes'], tab, (id) => onTab(id as PanelTab))
  return (
    <div className={cn('flex min-h-0 flex-col gap-3', className)} data-testid="focus-panel">
      <div role="tablist" aria-label="Panel" className="flex gap-1.5" onKeyDown={tabs.onKeyDown}>
        {(['chat', 'changes'] as const).map((id) => (
          <Button
            key={id} role="tab" size="sm" variant={tab === id ? 'secondary' : 'ghost'} aria-selected={tab === id} className="max-md:h-11"
            data-testid={`panel-tab-${id}`} tabIndex={tabs.tabIndex(id)} onClick={() => onTab(id)}
          >
            {id === 'chat' ? 'Chat' : `Changes${changesCount > 0 ? ` (${changesCount})` : ''}`}
          </Button>
        ))}
      </div>
      {working}
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto">{tab === 'chat' ? chat : changes}</div>
    </div>
  )
}
