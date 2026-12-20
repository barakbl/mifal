import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { useIsMobile } from '@/hooks/use-mobile'
import type { BriefVersion } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { diffLines, type DiffLine } from './briefDiff'
import { SECTION_BTN } from './touch'

const BY: Record<string, string> = { ai: 'first version', grill: 'after a grill', review: 'review applied', chat: 'chat edit accepted', you: 'edited by you', cli: 'from the CLI' }
export const byLabel = (by: string) => BY[by] ?? by

const LINE = { same: '', add: 'bg-emerald-100 text-emerald-950 dark:bg-emerald-950/50 dark:text-emerald-100', del: 'bg-red-100 text-red-950 line-through dark:bg-red-950/50 dark:text-red-100' }

function Lines({ lines, label }: { lines: DiffLine[]; label: string }) {
  return (
    <div aria-label={label} className="min-w-0 flex-1 rounded-lg border bg-card p-2 font-mono text-xs leading-relaxed">
      {lines.map((l, i) => (
        <p key={i} data-diff={l.kind} className={cn('min-h-4 px-1 break-words whitespace-pre-wrap', LINE[l.kind])}>{l.kind === 'add' ? '+ ' : l.kind === 'del' ? '− ' : '  '}{l.text}</p>
      ))}
    </div>
  )
}

interface Props { versions: BriefVersion[]; current: number; busy: boolean; onRestore: (v: number) => void; onClose: () => void }

/** The versions of a brief, a from / to pick and the changes between them: two columns side by side on a desktop, one
 *  column in a full-screen sheet on a phone. */
export function BriefHistory({ versions, current, busy, onRestore, onClose }: Props) {
  const mobile = useIsMobile()
  const last = versions.at(-1)?.version ?? 1
  const [to, setTo] = useState(last)
  const [from, setFrom] = useState(Math.max(1, last - 1))
  const text = (v: number) => versions.find((x) => x.version === v)?.text ?? ''
  const diff = diffLines(text(from), text(to))
  const pick = (value: number, set: (n: number) => void, label: string) => (
    <label className="flex items-center gap-2 text-sm">
      {label}
      <select value={value} onChange={(e) => set(Number(e.target.value))} className="h-11 rounded-lg border bg-background px-2 md:h-9">
        {versions.map((v) => <option key={v.version} value={v.version}>v{v.version} · {byLabel(v.by)}</option>)}
      </select>
    </label>
  )
  const body = (
    <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto p-4 md:p-0" data-testid="brief-history">
      <div className="flex flex-wrap items-center gap-3">
        {pick(from, setFrom, 'Compare')}{pick(to, setTo, 'with')}
        {from !== current && (
          <Button type="button" variant="outline" className={SECTION_BTN} disabled={busy} onClick={() => onRestore(from)}>Restore v{from}</Button>
        )}
      </div>
      {from === to ? (
        <p className="text-sm text-muted-foreground">Pick two different versions to see what changed.</p>
      ) : mobile ? (
        <Lines lines={diff} label={`Changes from v${from} to v${to}`} />
      ) : (
        <div className="flex gap-3">
          <Lines lines={diff.filter((l) => l.kind !== 'add')} label={`v${from}`} />
          <Lines lines={diff.filter((l) => l.kind !== 'del')} label={`v${to}`} />
        </div>
      )}
    </div>
  )
  if (mobile) {
    return (
      <Sheet open onOpenChange={(o) => { if (!o) onClose() }}>
        <SheetContent side="bottom" className="h-dvh max-h-dvh w-full">
          <SheetHeader><SheetTitle>Brief history</SheetTitle><SheetDescription>Changes between two versions.</SheetDescription></SheetHeader>
          {body}
        </SheetContent>
      </Sheet>
    )
  }
  return (
    <div className="mt-3 rounded-xl border bg-muted/30 p-3">
      <div className="mb-2 flex items-center justify-between"><h3 className="text-sm font-semibold">Brief history</h3><Button type="button" variant="ghost" className={SECTION_BTN} onClick={onClose}>Close history</Button></div>
      {body}
    </div>
  )
}
