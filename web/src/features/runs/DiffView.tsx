import { Hint } from '@/components/hint'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ChevronRightIcon, FileDiffIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import type { DiffFileStat } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useStepFile } from './hooks'
import { parseUnifiedDiff, type DiffFile } from './lib/diff'
import { clearDiffFocus, onDiffFocus, pendingDiffFocus, type DiffFocus } from './lib/diffFocus'

const FILE_COLLAPSE_LINES = 300
const TOTAL_COLLAPSE_LINES = 600
const FILE_RENDER_CAP = 1500

function Counts({ add, del, className }: { add: number; del: number; className?: string }) {
  return (
    <span className={cn('inline-flex shrink-0 gap-1.5 font-mono text-xs tabular-nums', className)}>
      <span className="text-status-ok-text">+{add}</span>
      <span className="text-status-fail-text">−{del}</span>
    </span>
  )
}

function visibleHunks(file: DiffFile, cap: number) {
  let budget = cap
  const out: { h: DiffFile['hunks'][number]; hi: number; rows: DiffFile['hunks'][number]['lines'] }[] = []
  file.hunks.forEach((h, hi) => {
    if (budget <= 0) return
    budget -= 1
    const rows = h.lines.slice(0, Math.max(0, budget))
    budget -= rows.length
    out.push({ h, hi, rows })
  })
  return out
}

const STATUS_LABEL: Record<DiffFile['status'], string | null> = { modified: null, added: 'new', deleted: 'deleted', renamed: 'renamed' }

const FileSection = memo(function FileSection({ file, id, defaultOpen, focused = false, onFocused }: { file: DiffFile; id: string; defaultOpen: boolean; focused?: boolean; onFocused?: () => void }) {
  const [chosen, setChosen] = useState<boolean | null>(null) // null: not toggled by hand yet
  const open = chosen ?? defaultOpen
  const setOpen = (f: (o: boolean) => boolean) => setChosen(f(open))
  const ref = useRef<HTMLElement>(null)
  // a "Where to look" link: open this file (and keep it open once the link is spent) and bring it into view
  const spent = useRef(onFocused)
  spent.current = onFocused
  useEffect(() => {
    if (focused) setChosen(true)
  }, [focused])
  // scroll once the file is open (its body is in the page), then the link is spent: no timer
  useEffect(() => {
    if (!focused || !open) return
    ref.current?.scrollIntoView?.({ block: 'start' })
    spent.current?.()
  }, [focused, open])
  const [all, setAll] = useState(false)
  const total = file.hunks.reduce((n, h) => n + h.lines.length + 1, 0)
  const label = STATUS_LABEL[file.status]
  return (
    <section ref={ref} id={id} data-testid="diff-file" data-focused={focused || undefined} className="scroll-mt-16 overflow-hidden rounded-lg border bg-card">
      <h5>
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((o) => !o)}
          className="flex w-full items-center gap-2 bg-muted/50 px-2.5 py-1.5 text-left outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-inset"
        >
          <ChevronRightIcon className={cn('size-3.5 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none', open && 'rotate-90')} />
          <Hint focusable={false} text={file.path} className="min-w-0 flex-1"><span className="min-w-0 flex-1 truncate font-mono text-xs">
            {file.status === 'renamed' && file.oldPath ? `${file.oldPath} → ${file.path}` : file.path}
          </span></Hint>
          {label && <span className="rounded-full bg-muted px-1.5 text-[10.5px] font-medium text-muted-foreground">{label}</span>}
          <Counts add={file.additions} del={file.deletions} />
        </button>
      </h5>
      {open && (
        <div className="overflow-x-auto border-t">
          {file.binary ? (
            <p className="px-3 py-2 text-xs text-muted-foreground">Binary file not shown.</p>
          ) : file.hunks.length === 0 ? (
            <p className="px-3 py-2 text-xs text-muted-foreground">No content changes.</p>
          ) : (
            <table className="w-full border-collapse font-mono text-xs leading-[1.55]">
              <tbody>
                {visibleHunks(file, all ? Infinity : FILE_RENDER_CAP).map(({ h, hi, rows }) => [
                  <tr key={`h${hi}`} className="bg-status-active/10 text-muted-foreground">
                    <td colSpan={3} className="px-3 py-0.5 whitespace-pre select-none">{h.header}</td>
                  </tr>,
                  ...rows.map((l, li) => (
                    <tr
                      key={`${hi}-${li}`}
                      className={cn(l.type === 'add' && 'bg-status-ok/12', l.type === 'del' && 'bg-status-fail/12', l.type === 'note' && 'text-muted-foreground italic')}
                    >
                      <td className={cn('w-10 min-w-10 px-1.5 text-right text-[11px] text-muted-foreground/70 select-none', l.type === 'add' && 'bg-status-ok/15', l.type === 'del' && 'bg-status-fail/15')}>{l.oldNo ?? ''}</td>
                      <td className={cn('w-10 min-w-10 px-1.5 text-right text-[11px] text-muted-foreground/70 select-none', l.type === 'add' && 'bg-status-ok/15', l.type === 'del' && 'bg-status-fail/15')}>{l.newNo ?? ''}</td>
                      <td className="pr-4 pl-2 whitespace-pre">
                        <span aria-hidden className={cn('mr-1.5 inline-block w-2 select-none', l.type === 'add' && 'text-status-ok-text', l.type === 'del' && 'text-status-fail-text')}>
                          {l.type === 'add' ? '+' : l.type === 'del' ? '−' : ' '}
                        </span>
                        {l.text}
                      </td>
                    </tr>
                  )),
                ])}
              </tbody>
            </table>
          )}
          {!all && total > FILE_RENDER_CAP && (
            <div className="border-t bg-muted/30 p-2 text-center">
              <Button variant="ghost" size="xs" onClick={() => setAll(true)}>Show all {total.toLocaleString()} lines</Button>
            </div>
          )}
        </div>
      )}
    </section>
  )
})

export function DiffBody({ patch, stats, focusPath, onFocused }: { patch: string; stats?: DiffFileStat[] | null; focusPath?: string | null; onFocused?: () => void }) {
  const files = useMemo(() => parseUnifiedDiff(patch), [patch])
  const lineTotal = useMemo(() => files.reduce((n, f) => n + f.hunks.reduce((m, h) => m + h.lines.length, 0), 0), [files])
  const collapseAll = lineTotal > TOTAL_COLLAPSE_LINES
  if (files.length === 0) return <p className="text-sm text-muted-foreground">The diff is empty.</p>
  const statByPath = new Map((stats ?? []).map((s) => [s.path, s]))
  const list = files.map((f, idx) => ({ idx, path: f.path, additions: statByPath.get(f.path)?.additions ?? f.additions, deletions: statByPath.get(f.path)?.deletions ?? f.deletions }))
  const add = list.reduce((n, f) => n + f.additions, 0)
  const del = list.reduce((n, f) => n + f.deletions, 0)
  return (
    <div className="space-y-3" data-testid="diff-view">
      <div className="rounded-lg border bg-card">
        <div className="flex items-center gap-2 border-b px-2.5 py-1.5 text-xs text-muted-foreground">
          <FileDiffIcon className="size-3.5" aria-hidden />
          <span>{list.length} file{list.length === 1 ? '' : 's'} changed</span>
          <Counts add={add} del={del} className="ml-auto" />
        </div>
        <ul className="max-h-44 divide-y overflow-y-auto">
          {list.map((f) => (
            <li key={f.idx}>
              <button
                type="button"
                onClick={() => document.getElementById(`diff-file-${f.idx}`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' })}
                className="flex w-full items-center gap-2 px-2.5 py-1 text-left outline-none hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-inset"
              >
                <Hint focusable={false} text={f.path} className="min-w-0 flex-1"><span className="min-w-0 flex-1 truncate font-mono text-xs">{f.path}</span></Hint>
                <Counts add={f.additions} del={f.deletions} />
              </button>
            </li>
          ))}
        </ul>
      </div>
      {collapseAll && <p className="text-xs text-muted-foreground">Large diff: files are collapsed. Expand the ones you need.</p>}
      {files.map((f, i) => (
        <FileSection
          key={`${f.path}-${i}`}
          file={f}
          id={`diff-file-${i}`}
          focused={focusPath != null && (f.path === focusPath || f.oldPath === focusPath)}
          onFocused={onFocused}
          defaultOpen={!collapseAll && f.hunks.reduce((n, h) => n + h.lines.length, 0) <= FILE_COLLAPSE_LINES}
        />
      ))}
    </div>
  )
}

export function DiffView({ ticket, seq, step, stats }: { ticket: string; seq: number; step: string; stats: DiffFileStat[] | null }) {
  const q = useStepFile(ticket, seq, step, 'diff.patch')
  const [focus, setFocus] = useState<DiffFocus | null>(() => pendingDiffFocus(step))
  useEffect(() => onDiffFocus((f) => { if (f.step === step) setFocus(f) }), [step])
  // the link is spent once the file is open and scrolled to: a later visit to the tab does not jump again
  const spend = useCallback(() => { if (focus) clearDiffFocus(focus); setFocus(null) }, [focus])
  if (q.isPending) return <div className="space-y-2" aria-busy="true"><Skeleton className="h-16 w-full" /><Skeleton className="h-40 w-full" /></div>
  if (q.isError) return <p className="text-sm text-status-fail-text">Could not load the diff. <button className="underline" onClick={() => void q.refetch()}>Retry</button></p>
  return <DiffBody patch={q.data} stats={stats} focusPath={focus?.path} onFocused={spend} />
}
