import { useState } from 'react'
import { GitCompareIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { BriefVersion } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { diffLines } from './briefDiff'
import { noteDate } from './NotesSection'
import { SECTION_BTN } from './touch'

const BY: Record<string, string> = { ai: 'First version', grill: 'Updated after a grill', review: 'Review findings applied', chat: 'Chat edit accepted', you: 'Edited by you', cli: 'From the CLI' }
export const byLabel = (by: string) => BY[by] ?? by

interface Props {
  versions: BriefVersion[]
  current: number
  busy: boolean
  /** the two versions to compare when it opens (Compare with v1, the grill's Compare) */
  initial?: { from: number; to: number }
  onRestore: (v: number) => void
  onClose: () => void
}

/** History inside the brief card: the versions on the left, the comparison of the picked one with the one before it on the
 *  right (stacked on a phone), with Restore and Done. Added lines are green, removed ones red. */
export function BriefHistory({ versions, current, busy, initial, onRestore, onClose }: Props) {
  const last = versions.at(-1)?.version ?? 1
  const [range, setRange] = useState(initial ?? { from: Math.max(1, last - 1), to: last })
  const { from, to } = range
  const text = (v: number) => versions.find((x) => x.version === v)?.text ?? ''
  const changed = from === to ? [] : diffLines(text(from), text(to)).filter((l) => l.kind !== 'same' && l.text.trim() !== '')
  return (
    <div data-testid="brief-history" className="grid gap-3 md:grid-cols-[minmax(11rem,1fr)_2fr]">
      <ol aria-label="Versions" className="flex flex-col gap-2">
        {[...versions].reverse().map((v) => {
          const on = v.version === to
          return (
            <li key={v.version}>
              <button
                type="button"
                aria-current={on ? 'true' : undefined}
                onClick={() => setRange({ from: Math.max(1, v.version - 1), to: v.version })}
                className={cn('flex min-h-11 w-full flex-col gap-0.5 rounded-lg border p-2.5 text-left text-sm outline-offset-2', on ? 'border-blue-400 bg-blue-50 dark:border-blue-500/60 dark:bg-blue-500/10' : 'border-dashed hover:bg-muted/50')}
              >
                <span className="font-semibold">v{v.version}{v.version === current ? ' · current' : ''}</span>
                <span>{byLabel(v.by)}</span>
                <span className="text-xs text-muted-foreground">{noteDate(v.created_at)}</span>
              </button>
            </li>
          )
        })}
      </ol>
      <div className="flex min-w-0 flex-col overflow-hidden rounded-lg border">
        <div className="flex items-center gap-2 border-b bg-muted/40 px-3 py-2 text-sm font-medium">
          <GitCompareIcon className="size-4" aria-hidden />
          {from === to ? <>v{to}</> : <>Compare <strong>v{from}</strong> → <strong>v{to}</strong></>}
        </div>
        <div className="flex justify-end gap-2 p-2">
          {from !== to && from !== current && <Button type="button" variant="outline" className={SECTION_BTN} disabled={busy} onClick={() => onRestore(from)}>Restore v{from}</Button>}
          <Button type="button" className={SECTION_BTN} onClick={onClose}>Done</Button>
        </div>
        <div aria-label={`Changes from v${from} to v${to}`} className="min-h-24 flex-1">
          {from === to ? (
            <p className="p-3 text-sm text-muted-foreground">This is the first version: nothing to compare it with.</p>
          ) : changed.length === 0 ? (
            <p className="p-3 text-sm text-muted-foreground">No difference between these two versions.</p>
          ) : changed.map((l, i) => (
            <p key={i} data-diff={l.kind} className={cn('flex gap-2 px-3 py-1.5 text-sm break-words whitespace-pre-wrap', l.kind === 'add' ? 'bg-emerald-100 text-emerald-950 dark:bg-emerald-500/15 dark:text-emerald-100' : 'bg-red-100 text-red-950 line-through dark:bg-red-500/15 dark:text-red-100')}>
              <span aria-hidden>{l.kind === 'add' ? '+' : '−'}</span><span>{l.text}</span>
            </p>
          ))}
        </div>
      </div>
    </div>
  )
}
