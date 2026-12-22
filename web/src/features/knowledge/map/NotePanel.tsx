import { useEffect, useId, useRef, useState } from 'react'
import { CheckIcon, ClockIcon, ExternalLinkIcon, FileTextIcon, FolderIcon, RefreshCwIcon, SparklesIcon } from 'lucide-react'
import { Sheet, SheetContent, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Button, buttonVariants } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { useIsMobile } from '@/hooks/use-mobile'
import { LoadError } from '@/features/settings/layout'
import { cn } from '@/lib/utils'
import { HttpError } from '@/lib/api/client'
import type { BrainNoteDetail } from '@/lib/api/types'
import { useBrainMap, useBrainNote, useRecheckNote } from '../hooks'
import { NoteAsk } from './NoteAsk'
import { FullText, HistoryTab, LinksTab, OverviewTab, UsageTab } from './NoteTabs'
import { CLUSTER_LABEL, clusterColor, clusterOf } from './style'

type Tab = 'overview' | 'usage' | 'history' | 'links'
const TABS: [Tab, string][] = [['overview', 'Overview'], ['usage', 'Usage'], ['history', 'History'], ['links', 'Links']]

function Badge({ tone, children }: { tone: 'warn' | 'bad' | 'info' | 'muted'; children: string }) {
  const c = { warn: 'bg-amber-500/15 text-amber-800 dark:text-amber-300', bad: 'bg-destructive/15 text-destructive', info: 'bg-sky-500/15 text-sky-800 dark:text-sky-300', muted: 'bg-muted text-muted-foreground' }[tone]
  return <span className={cn('inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium', c)}>{children}</span>
}

function Banner({ tone, children, testId }: { tone: 'info' | 'warn'; children: React.ReactNode; testId: string }) {
  return (
    <div role="status" data-testid={testId} className={cn('flex gap-2 rounded-xl border p-3 text-sm', tone === 'info' ? 'border-sky-500/30 bg-sky-500/10' : 'border-amber-500/30 bg-amber-500/10')}>
      <ClockIcon className="mt-0.5 size-4 shrink-0" /><div>{children}</div>
    </div>
  )
}

function Skel() {
  return (
    <div role="status" aria-label="Loading note" aria-busy="true" data-testid="note-loading" className="grid gap-3">
      <Skeleton className="h-4 w-2/5" /><Skeleton className="h-7 w-4/5" /><Skeleton className="h-4 w-3/5" />
      <div className="flex gap-2"><Skeleton className="h-9 w-1/5" /><Skeleton className="h-9 w-1/5" /><Skeleton className="h-9 w-1/5" /></div>
      <Skeleton className="h-24 w-full" /><Skeleton className="h-4 w-11/12" /><Skeleton className="h-4 w-8/12" />
    </div>
  )
}

function Body({ d, titles, onOpen, noteId }: { d: BrainNoteDetail; titles: Record<string, string>; onOpen: (id: string) => void; noteId: string }) {
  const [tab, setTab] = useState<Tab>('overview')
  const [full, setFull] = useState(false)
  const [ask, setAsk] = useState(false)
  // once opened, Ask stays mounted (hidden) so an unsent or failed question survives Back; another note remounts Body
  const [askedOnce, setAskedOnce] = useState(false)
  const recheck = useRecheckNote()
  const base = useId()
  const n = d.note
  const cluster = clusterOf(n)
  const queued = recheck.isSuccess
  const waiting = n.recheck_pending || queued
  const link = (t: string) => {
    const id = Object.keys(titles).find((k) => k === t || k.endsWith(`/${t}`))
    if (id) onOpen(id)
  }
  const counts: Partial<Record<Tab, number>> = { usage: n.opened + n.cited, links: d.links_out.filter((l) => !l.broken).length + d.links_in.length }
  return (
    <>
    {askedOnce && <div hidden={!ask}><NoteAsk d={d} noteId={noteId} onBack={() => setAsk(false)} onLink={link} /></div>}
    <div className="grid grid-cols-[minmax(0,1fr)] min-w-0 gap-4" hidden={ask}>
      <header className="grid grid-cols-[minmax(0,1fr)] gap-2">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 font-medium" style={{ ['--tc' as string]: clusterColor(cluster) }}>
            <span className="size-2 rounded-full bg-[var(--tc)]" />{n.is_hub ? 'Hub' : CLUSTER_LABEL[cluster]}{n.kind && ` · ${n.kind}`}
          </span>
          <span className="min-w-0 text-muted-foreground [overflow-wrap:anywhere]">{n.repos[0] ?? ''}</span>
        </div>
        <h2 className="text-lg font-semibold leading-snug [overflow-wrap:anywhere]" data-testid="note-title">{n.title}</h2>
        <p className="font-mono text-xs text-muted-foreground [overflow-wrap:anywhere]">{n.path}</p>
        <div className="flex flex-wrap gap-1.5">
          {n.stale && <Badge tone="warn">stale</Badge>}
          {waiting && <Badge tone="info">queued</Badge>}
          {d.pending && <Badge tone="warn">pending</Badge>}
          {d.broken.length > 0 && <Badge tone="bad">broken links</Badge>}
          {n.opened + n.cited === 0 && <Badge tone="muted">never opened</Badge>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" className="max-md:h-11" data-testid="note-ask-open" onClick={() => { setAskedOnce(true); setAsk(true) }}><SparklesIcon />Ask about this note</Button>
          {n.obsidian_url && (
            <a href={n.obsidian_url} className={cn(buttonVariants({ variant: 'outline', size: 'sm' }), 'max-md:h-11')}><ExternalLinkIcon />Open in Obsidian</a>
          )}
          <Button variant="outline" size="sm" className="max-md:h-11" onClick={() => { setFull(false); setTab('overview'); document.getElementById('note-sources')?.scrollIntoView({ block: 'center' }) }}>
            <FolderIcon />Sources ({n.sources.length})
          </Button>
          <Button variant="outline" size="sm" className="max-md:h-11" data-testid="note-recheck" disabled={waiting || recheck.isPending} onClick={() => recheck.mutate(noteId)}>
            {queued ? <CheckIcon /> : <RefreshCwIcon className={recheck.isPending ? 'animate-spin' : ''} />}{waiting ? 'Re-check queued' : 'Re-check now'}
          </Button>
        </div>
      </header>
      {queued ? (
        <Banner tone="info" testId="note-recheck-banner"><strong>Re-check queued</strong>{recheck.data && recheck.data.position > 0 ? ` · ${ordinal(recheck.data.position)} in the librarian queue` : ''}. It checks the note against the code and the result (confirmed, rewrite or retire) lands in History. A rewrite goes to the pending diff.</Banner>
      ) : n.recheck_pending ? (
        <Banner tone="warn" testId="note-recheck-banner"><strong>Queued for re-check</strong> · a merge touched the code this note cites, or it was never checked.</Banner>
      ) : null}
      {d.pending && <Banner tone="warn" testId="note-pending-banner"><strong>Pending in the diff</strong> · this note is {d.pending} by the librarian and waits for approval on the Notes tab.</Banner>}
      {full ? (
        <FullText d={d} onBack={() => setFull(false)} onLink={link} />
      ) : (
        <>
          <div role="tablist" aria-label="Note sections" className="flex min-w-0 gap-1 overflow-x-auto border-b">
            {TABS.map(([k, label]) => (
              <button key={k} type="button" role="tab" id={`${base}-${k}`} aria-selected={tab === k} aria-controls={`${base}-panel`} onClick={() => setTab(k)}
                className={cn('-mb-px inline-flex h-10 shrink-0 items-center gap-1.5 border-b-2 px-2.5 md:px-3 text-sm font-medium max-md:h-11', tab === k ? 'border-primary text-foreground' : 'border-transparent text-muted-foreground hover:text-foreground')}>
                {label}{counts[k] !== undefined && <span className="rounded-full bg-muted px-1.5 text-[11px] tabular-nums">{counts[k]}</span>}
              </button>
            ))}
          </div>
          <div role="tabpanel" className="min-w-0" id={`${base}-panel`} aria-labelledby={`${base}-${tab}`}>
            {tab === 'overview' && <OverviewTab d={d} onFull={() => setFull(true)} />}
            {tab === 'usage' && <UsageTab d={d} />}
            {tab === 'history' && <HistoryTab d={d} />}
            {tab === 'links' && <LinksTab d={d} titles={titles} onOpen={onOpen} />}
          </div>
        </>
      )}
    </div>
    </>
  )
}

/** The phone sheet's grab bar: a tap or a vertical drag toggles between half height and expanded. */
function SheetHandle({ expanded, onToggle, onSet }: { expanded: boolean; onToggle: () => void; onSet: (v: boolean) => void }) {
  const startY = useRef<number | null>(null)
  const dragged = useRef(false)
  return (
    <button
      type="button" data-testid="note-sheet-handle" aria-label={expanded ? 'Collapse note' : 'Expand note'} aria-expanded={expanded}
      className="absolute inset-x-0 top-0 z-10 flex h-11 touch-none items-center justify-center"
      onPointerDown={(e) => { startY.current = e.clientY; dragged.current = false; e.currentTarget.setPointerCapture?.(e.pointerId) }}
      onPointerUp={(e) => {
        if (startY.current === null) return
        const dy = e.clientY - startY.current
        startY.current = null
        if (dy < -40) { dragged.current = true; onSet(true) } else if (dy > 40) { dragged.current = true; onSet(false) }
      }}
      onClick={() => { if (dragged.current) { dragged.current = false; return } onToggle() }}
    >
      <span className="h-1 w-9 rounded-full bg-muted-foreground/40" />
    </button>
  )
}

const ordinal = (n: number) => `${n}${['th', 'st', 'nd', 'rd'][(n % 100 >> 3) ^ 1 && n % 10 < 4 ? n % 10 : 0]}`

/** The selected note of the map: a right slide-in on desktop, a bottom sheet on a phone. Read-only; editing stays in the pending diff. */
export function NotePanel({ noteId, onSelect, onClose }: { noteId: string | null; onSelect: (id: string) => void; onClose: () => void }) {
  const mobile = useIsMobile()
  const q = useBrainNote(noteId)
  const map = useBrainMap()
  const titles: Record<string, string> = Object.fromEntries((map.data?.notes ?? []).map((n) => [n.id, n.title]))
  // keep the last note on screen while the sheet slides out
  const [shown, setShown] = useState<string | null>(noteId)
  useEffect(() => { if (noteId) setShown(noteId) }, [noteId])
  const [expanded, setExpanded] = useState(false)
  useEffect(() => { setExpanded(false) }, [noteId])
  const notFound = q.error instanceof HttpError && q.error.status === 404
  const title = q.data?.note.title ?? 'Note'
  return (
    <Sheet open={!!noteId} onOpenChange={(o) => { if (!o) onClose() }}>
      <SheetContent
        side={mobile ? 'bottom' : 'right'}
        data-testid="note-panel"
        aria-describedby={undefined}
        overlay={!mobile}
        className={cn('brain-map gap-0 data-[side=bottom]:rounded-t-2xl data-[side=bottom]:transition-[height,transform,opacity]', expanded ? 'data-[side=bottom]:h-[88dvh]' : 'data-[side=bottom]:h-[50dvh]', 'data-[side=right]:w-full data-[side=right]:sm:max-w-[36rem]')}
      >
        {mobile && <SheetHandle expanded={expanded} onToggle={() => setExpanded((v) => !v)} onSet={setExpanded} />}
        <SheetHeader className="sr-only"><SheetTitle>{title}</SheetTitle></SheetHeader>
        <div className="min-h-0 min-w-0 flex-1 overflow-y-auto overflow-x-hidden [overflow-wrap:anywhere] p-4 pt-12 md:p-5 md:pt-14" data-testid="note-panel-body" key={shown ?? ''}>
          {q.isPending ? <Skel />
            : notFound ? (
              <div role="status" data-testid="note-not-found" className="grid justify-items-center gap-2 rounded-2xl border bg-card px-5 py-10 text-center">
                <FileTextIcon className="size-8 text-muted-foreground" />
                <h2 className="text-base font-semibold">This note is not in the vault anymore</h2>
                <p className="font-mono text-xs text-muted-foreground [overflow-wrap:anywhere]">{noteId}</p>
                <p className="text-sm text-muted-foreground">It may have been retired or renamed in a recent merge. The link that brought you here is out of date.</p>
                <Button className="mt-2 max-md:h-11" onClick={onClose}>Back to the map</Button>
              </div>
            ) : q.isError ? (
              <LoadError title="Could not load the note" error={q.error} onRetry={() => void q.refetch()} retrying={q.isFetching} testId="note-error" />
            ) : q.data && shown ? <Body d={q.data} titles={titles} onOpen={onSelect} noteId={shown} /> : null}
        </div>
      </SheetContent>
    </Sheet>
  )
}
