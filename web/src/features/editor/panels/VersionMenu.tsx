import { useState } from 'react'
import { Check, ChevronDown, History, PencilLine } from 'lucide-react'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { cn } from '@/lib/utils'
import { formatRelative } from '../lib/hooks'
import { usePersistence } from '../persistence'

/** Label of the current position in the history: `Draft`, `v3 · active`, `v3`, or the version being viewed. */
export function useVersionLabel() {
  const p = usePersistence()
  if (p.viewing != null) {
    return { text: `v${p.viewing}${p.activeVersion === p.viewing ? ' · active' : ''}`, kind: 'view' as const }
  }
  if (p.hasDraft || p.latestVersion == null) return { text: 'Draft', kind: 'draft' as const }
  return { text: `v${p.latestVersion}${p.activeVersion === p.latestVersion ? ' · active' : ''}`, kind: 'latest' as const }
}

export function ActiveBadge({ className }: { className?: string }) {
  return (
    <span
      data-testid="version-active-badge"
      className={cn('inline-flex h-4 shrink-0 items-center rounded-full bg-status-ok/12 px-1.5 text-[10px] font-medium text-status-ok-text ring-1 ring-inset ring-status-ok/25', className)}
    >
      Active
    </span>
  )
}

/** Top-bar version control: current position + the version history. Picking a version opens it read-only (`?v=N`). */
export function VersionMenu({ className }: { className?: string }) {
  const p = usePersistence()
  const [open, setOpen] = useState(false)
  const label = useVersionLabel()
  const versions = [...p.detail.versions].reverse()
  const editing = p.viewing == null
  const showDraftRow = p.hasDraft || p.latestVersion == null

  const pick = (fn: () => void) => () => {
    setOpen(false)
    fn()
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        data-testid="version-menu"
        data-kind={label.kind}
        aria-label={`Version: ${label.text}. Show history`}
        className={cn(
          'inline-flex h-7 max-w-full items-center gap-1.5 rounded-md border px-2 text-xs font-medium whitespace-nowrap outline-none transition-colors max-md:h-8',
          'hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 data-popup-open:bg-muted',
          label.kind === 'draft' && 'border-status-warn/40 text-foreground',
          label.kind === 'view' && 'border-foreground/30',
          className,
        )}
      >
        {label.kind === 'draft' ? <PencilLine className="size-3.5 text-status-warn-text" aria-hidden /> : <History className="size-3.5 text-muted-foreground" aria-hidden />}
        <span className="truncate">{label.text}</span>
        <ChevronDown className="size-3 shrink-0 text-muted-foreground" aria-hidden />
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[min(24rem,calc(100vw-1rem))] gap-0 p-0" data-testid="version-popover">
        <div className="border-b px-3 py-2 text-xs font-medium text-muted-foreground">Version history</div>
        <ul className="max-h-[min(60dvh,26rem)] overflow-y-auto p-1" aria-label="Versions">
          {showDraftRow && (
            <li>
              <button
                type="button"
                data-testid="version-item-draft"
                aria-current={editing ? 'true' : undefined}
                onClick={pick(p.backToDraft)}
                className={cn(ROW, editing && 'bg-muted')}
              >
                <PencilLine className="mt-0.5 size-4 shrink-0 text-status-warn-text" aria-hidden />
                <span className="min-w-0 flex-1">
                  <span className="flex items-center gap-2 text-sm font-medium">
                    Draft
                    <span className="text-xs font-normal text-muted-foreground">
                      {p.latestVersion != null ? `based on v${p.latestVersion}` : 'not published yet'}
                    </span>
                  </span>
                  <span className="block text-xs text-muted-foreground">Unpublished changes{p.detail.draft_updated_at ? `, saved ${formatRelative(p.detail.draft_updated_at)}` : ''}</span>
                </span>
                {editing && <Check className="mt-0.5 size-4 shrink-0" aria-hidden />}
              </button>
            </li>
          )}
          {versions.length === 0 && <li className="px-3 py-4 text-center text-xs text-muted-foreground">No versions yet. Publish to create v1.</li>}
          {versions.map((v) => {
            const isViewing = p.viewing === v.version
            const isActive = p.activeVersion === v.version
            return (
              <li key={v.version}>
                <button
                  type="button"
                  data-testid={`version-item-${v.version}`}
                  aria-current={isViewing || (editing && !showDraftRow && v.version === p.latestVersion) ? 'true' : undefined}
                  onClick={pick(() => (editing && !showDraftRow && v.version === p.latestVersion ? undefined : p.openVersion(v.version)))}
                  className={cn(ROW, isViewing && 'bg-muted')}
                >
                  <History className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center gap-2 text-sm font-medium">
                      v{v.version}
                      {isActive && <ActiveBadge />}
                      <span className="ml-auto text-xs font-normal text-muted-foreground">{formatRelative(v.created_at)}</span>
                    </span>
                    <span className="block truncate text-xs text-muted-foreground">
                      {v.node_count} node{v.node_count === 1 ? '' : 's'}
                      {v.note ? ` · ${v.note}` : ''}
                    </span>
                  </span>
                  {isViewing && <Check className="mt-0.5 size-4 shrink-0" aria-hidden />}
                </button>
              </li>
            )
          })}
        </ul>
      </PopoverContent>
    </Popover>
  )
}

const ROW = 'flex min-h-11 w-full items-start gap-2.5 rounded-md px-2.5 py-2 text-left outline-none hover:bg-muted focus-visible:bg-muted md:min-h-0'
