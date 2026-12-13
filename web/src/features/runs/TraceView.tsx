import { Hint } from '@/components/hint'
import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowDownIcon, BrainIcon, ChevronRightIcon, CircleAlertIcon, CopyIcon, FilePlusIcon, FileTextIcon, FolderSearchIcon, GaugeIcon,
  LoaderCircleIcon, PencilIcon, ScrollTextIcon, SearchIcon, TerminalIcon, TimerOffIcon, WrenchIcon, type LucideIcon,
} from 'lucide-react'
import { useLocation } from 'react-router'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { api } from '@/lib/api/client'
import type { TraceEntry } from '@/lib/api/types'
import { formatCost, formatTokens } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { MarkdownPreview } from '@/features/editor/inspector/MarkdownPreview'
import { useRepoId } from '@/lib/repo'
import { CodeBlock } from './common'
import { useTrace } from './hooks'
import {
  filterCounts, filterItems, formatBytes, groupTrace, relTime, resultStats, toolKind, toolPreview,
  type ToolKind, type TraceFilter, type TraceItem,
} from './lib/trace'

const TOOL_ICON: Record<ToolKind, LucideIcon> = {
  read: FileTextIcon, edit: PencilIcon, write: FilePlusIcon, bash: TerminalIcon, grep: SearchIcon, glob: FolderSearchIcon, other: WrenchIcon,
}
const PAGE_SIZE = 200

interface Ctx { ticket: string; seq: number; step: string; start: string | null; agent?: number | null; target?: string | null }

/** The entry the URL points at: `?tr=<id>` (from a ref link) or `#tr-<id>`. */
function targetFromUrl(step: string, hash: string, search: string): string | null {
  const m = /^#tr-([0-9a-f]{12})$/.exec(hash)
  if (m) return m[1]
  const at = /^#step-(.+)$/.exec(hash)?.[1] // `?tr=` belongs to the step in the hash
  if (at && at !== step) return null
  return new URLSearchParams(search).get('tr')?.match(/^[0-9a-f]{12}$/)?.[0] ?? null
}

/** The entry's id (`tr:<id>`): click to copy a reference, or open `#tr-<id>` to jump to and highlight it. */
function IdChip({ id }: { id: string }) {
  const [copied, setCopied] = useState(false)
  const copy = () => {
    void navigator.clipboard?.writeText(`tr:${id}`).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500) }, () => {})
  }
  return (
    <>
      <button type="button" data-testid="trace-id" onClick={copy} aria-label={`Copy reference tr:${id}`} className="inline-flex min-h-6 items-center gap-1 rounded px-1.5 py-1 font-mono text-[10.5px] text-muted-foreground/70 outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 max-sm:min-h-9">
        tr:{id}<CopyIcon className="size-2.5" aria-hidden />
      </button>
      <span role="status" aria-live="polite" className="sr-only">{copied ? 'Reference copied' : ''}</span>
      <span aria-hidden className={cn('text-[10.5px] text-status-ok-text transition-opacity', copied ? 'opacity-100' : 'opacity-0')}>copied</span>
    </>
  )
}

function Rail({ icon: Icon, tone, children, ts, ctx, id }: { icon: LucideIcon; tone?: string; children: React.ReactNode; ts: string; ctx: Ctx; id?: string | null }) {
  const target = !!id && ctx.target === id
  return (
    <li id={id ? `tr-${id}` : undefined} data-highlight={target ? 'true' : undefined} className={cn('group/li relative flex gap-2.5 pb-2.5 pl-0.5 last:pb-0', target && 'rounded-md bg-status-active/10')}>
      <span className="absolute top-5 bottom-0 left-[11px] w-px bg-border group-last/li:hidden" aria-hidden />
      <span className={cn('relative z-[1] mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-full bg-muted ring-2 ring-background', tone ?? 'text-muted-foreground')}>
        <Icon className="size-3" aria-hidden />
      </span>
      <div className="min-w-0 flex-1">
        {children}
        {id && <div className="mt-0.5 flex items-center gap-1.5"><IdChip id={id} /></div>}
      </div>
      <time dateTime={ts} className="shrink-0 self-start pt-1 font-mono text-[10.5px] text-muted-foreground/70 tabular-nums">{relTime(ts, ctx.start)}</time>
    </li>
  )
}

function Collapsible({ title, defaultOpen = false, children, className, titleClass }: { title: React.ReactNode; defaultOpen?: boolean; children: React.ReactNode; className?: string; titleClass?: string }) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <div className={className}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className={cn('flex max-w-full items-center gap-1 rounded text-left text-xs outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50', titleClass ?? 'text-muted-foreground')}
      >
        <ChevronRightIcon className={cn('size-3 shrink-0 transition-transform motion-reduce:transition-none', open && 'rotate-90')} />
        {title}
      </button>
      {open && <div className="mt-1.5">{children}</div>}
    </div>
  )
}

function ToolResultBody({ result, ctx }: { result: TraceEntry; ctx: Ctx }) {
  const repo = useRepoId()
  const [full, setFull] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const loadFull = async () => {
    if (!result.blob) return
    setLoading(true)
    setErr(null)
    try { setFull(await api.getStepFile(repo, ctx.ticket, ctx.seq, ctx.step, result.blob, ctx.agent)) } catch { setErr('Could not load the full output') } finally { setLoading(false) }
  }
  const text = full ?? result.text ?? ''
  return (
    <div className="space-y-1.5">
      {text ? <CodeBlock className={cn(result.is_error && 'bg-status-fail/8 ring-status-fail/20')}>{text}</CodeBlock> : <p className="text-xs text-muted-foreground italic">No output</p>}
      {result.truncated && full == null && (
        <div className="flex items-center gap-2">
          <Button variant="outline" size="xs" onClick={() => void loadFull()} disabled={loading || !result.blob}>
            {loading && <LoaderCircleIcon className="animate-spin" />}
            Show full output ({formatBytes(result.bytes)})
          </Button>
          {err && <span className="text-xs text-status-fail-text">{err}</span>}
        </div>
      )}
    </div>
  )
}

function ToolCall({ use, result, ctx, running }: { use: TraceEntry; result: TraceEntry | null; ctx: Ctx; running: boolean }) {
  const kind = toolKind(use.tool)
  const Icon = TOOL_ICON[kind]
  const isErr = result?.is_error === true
  const [open, setOpen] = useState(isErr)
  const pending = !result && running
  const preview = toolPreview(use.tool, use.input)
  return (
    <Rail icon={Icon} ts={use.ts} ctx={ctx} id={use.id} tone={isErr ? 'bg-status-fail/15 text-status-fail-text' : 'text-foreground/70'}>
      <div data-testid="trace-tool" className={cn('rounded-lg border bg-card', isErr && 'border-status-fail/40')}>
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((o) => !o)}
          className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left outline-none hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring/50"
        >
          <span className="shrink-0 text-xs font-semibold">{use.tool ?? 'tool'}</span>
          <Hint focusable={false} text={preview} className="min-w-0 flex-1"><span className="min-w-0 flex-1 truncate font-mono text-xs text-muted-foreground">{preview}</span></Hint>
          {pending && <LoaderCircleIcon className="size-3.5 shrink-0 animate-spin text-status-active-text motion-reduce:animate-none" aria-label="Running" />}
          {isErr && <span className="shrink-0 text-[10.5px] font-medium text-status-fail-text">error</span>}
          <ChevronRightIcon className={cn('size-3.5 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none', open && 'rotate-90')} />
        </button>
        {open && (
          <div className="space-y-2.5 border-t px-2.5 py-2">
            {use.input && (
              <div className="space-y-1">
                <p className="text-[10.5px] font-medium tracking-wide text-muted-foreground uppercase">Input</p>
                <CodeBlock maxHeight="max-h-60">{JSON.stringify(use.input, null, 2)}</CodeBlock>
              </div>
            )}
            {result && (
              <div className="space-y-1">
                <p className={cn('text-[10.5px] font-medium tracking-wide uppercase', isErr ? 'text-status-fail-text' : 'text-muted-foreground')}>{isErr ? 'Error output' : 'Output'}{result.id && <span className="ml-2 font-mono tracking-normal normal-case">tr:{result.id}{use.id ? <> → <a href={`#tr-${use.id}`} data-testid="trace-ref" className="rounded underline outline-none focus-visible:ring-2 focus-visible:ring-ring/50 touch-target-inline">tr:{use.id}</a></> : null}</span>}</p>
                <ToolResultBody result={result} ctx={ctx} />
              </div>
            )}
            {!result && !pending && <p className="text-xs text-muted-foreground">No result recorded.</p>}
          </div>
        )}
      </div>
    </Rail>
  )
}

function EntryRow({ e, ctx }: { e: TraceEntry; ctx: Ctx }) {
  switch (e.kind) {
    case 'prompt':
      return (
        <Rail icon={ScrollTextIcon} ts={e.ts} ctx={ctx} id={e.id}>
          <Collapsible title={<>Prompt{e.bytes != null ? ` (${formatBytes(e.bytes)})` : e.text ? ` (${formatBytes(e.text.length)})` : ''}</>} titleClass="text-muted-foreground font-medium">
            <CodeBlock maxHeight="max-h-72">{e.text ?? ''}</CodeBlock>
          </Collapsible>
        </Rail>
      )
    case 'text':
      return (
        <Rail icon={BrainIcon} ts={e.ts} ctx={ctx} id={e.id} tone="bg-node-agent/12 text-node-agent">
          <div className="rounded-lg border bg-card px-3 py-2"><MarkdownPreview source={e.text ?? ''} /></div>
        </Rail>
      )
    case 'thinking':
      return (
        <Rail icon={BrainIcon} ts={e.ts} ctx={ctx} id={e.id}>
          <Collapsible title={<span className="italic">Thinking…</span>} defaultOpen={(e.text?.length ?? 0) < 160}>
            <p className="text-xs leading-relaxed whitespace-pre-wrap text-muted-foreground italic">{e.text}</p>
          </Collapsible>
        </Rail>
      )
    case 'tool_result': // orphan
      return (
        <Rail icon={WrenchIcon} ts={e.ts} ctx={ctx} id={e.id} tone={e.is_error ? 'text-status-fail-text' : undefined}>
          <Collapsible title={`${e.tool ?? 'Tool'} result`} defaultOpen={e.is_error === true}><ToolResultBody result={e} ctx={ctx} /></Collapsible>
        </Rail>
      )
    case 'result': {
      const s = resultStats(e)
      return (
        <Rail icon={GaugeIcon} ts={e.ts} ctx={ctx} id={e.id} tone="bg-status-ok/15 text-status-ok-text">
          <div data-testid="trace-result" className="flex flex-wrap gap-x-5 gap-y-1 rounded-lg border bg-card px-3 py-2 text-xs">
            <span className="font-semibold">Finished</span>
            {s.cost != null && <span><span className="text-muted-foreground">cost </span><span className="font-mono">{formatCost(s.cost)}</span></span>}
            {(s.input != null || s.output != null) && <span><span className="text-muted-foreground">fresh input / output </span><span className="font-mono">{formatTokens(s.input)} / {formatTokens(s.output)} (cache not counted)</span></span>}
            {s.turns != null && <span><span className="text-muted-foreground">turns </span><span className="font-mono">{s.turns}</span></span>}
            {s.stop && <span><span className="text-muted-foreground">stop </span><span className="font-mono">{s.stop}</span></span>}
          </div>
        </Rail>
      )
    }
    case 'error':
    case 'limit': {
      const lim = e.kind === 'limit'
      return (
        <Rail icon={lim ? TimerOffIcon : CircleAlertIcon} ts={e.ts} ctx={ctx} id={e.id} tone="bg-status-fail/15 text-status-fail-text">
          <div role="alert" className="rounded-lg border border-status-fail/40 bg-status-fail/8 px-3 py-2 text-xs">
            <span className="font-semibold text-status-fail-text">{lim ? 'Limit reached' : 'Error'}</span>
            {e.text && <p className="mt-0.5 break-words whitespace-pre-wrap">{e.text}</p>}
          </div>
        </Rail>
      )
    }
    default:
      return (
        <Rail icon={WrenchIcon} ts={e.ts} ctx={ctx} id={e.id}>
          <p className="pt-0.5 text-xs text-muted-foreground">{e.text ?? (e.data?.subtype as string | undefined) ?? 'system'}</p>
        </Rail>
      )
  }
}

const ItemRow = memo(function ItemRow({ item, ctx, running }: { item: TraceItem; ctx: Ctx; running: boolean }) {
  return item.type === 'tool'
    ? <ToolCall use={item.use} result={item.result} ctx={ctx} running={running} />
    : <EntryRow e={item.entry} ctx={ctx} />
})

const FILTERS: { id: TraceFilter; label: string }[] = [
  { id: 'all', label: 'All' }, { id: 'messages', label: 'Messages' }, { id: 'tools', label: 'Tools' }, { id: 'errors', label: 'Errors' },
]

export function TraceList({ items, ctx, running, live }: { items: TraceItem[]; ctx: Ctx; running: boolean; live: boolean }) {
  const loc = useLocation()
  const [limit, setLimit] = useState(PAGE_SIZE)
  const scroller = useRef<HTMLDivElement>(null)
  const [stick, setStick] = useState(true)
  const [target, setTarget] = useState<string | null>(() => targetFromUrl(ctx.step, window.location.hash, window.location.search))
  const tctx = useMemo(() => ({ ...ctx, target }), [ctx, target])
  const targetIndex = useMemo(() => (target ? items.findIndex((it) => (it.type === 'tool' ? it.use.id : it.entry.id) === target || (it.type === 'tool' && it.result?.id === target)) : -1), [items, target])
  // an entry hidden behind "Show N earlier" is brought into view
  const effLimit = targetIndex >= 0 ? Math.max(limit, items.length - targetIndex) : limit
  const hidden = Math.max(0, items.length - effLimit)
  // always render the tail; earlier entries come on demand
  const shown = hidden ? items.slice(hidden) : items
  const missing = !!target && targetIndex < 0

  const onScroll = useCallback(() => {
    const el = scroller.current
    if (!el) return
    setStick(el.scrollHeight - el.scrollTop - el.clientHeight < 48)
  }, [])

  // router navigations (pushState) fire no hashchange, so follow the router location too
  const first = useRef(true)
  useEffect(() => {
    if (first.current) { first.current = false; return } // the initial target came from window.location
    setTarget(targetFromUrl(ctx.step, loc.hash, loc.search))
  }, [ctx.step, loc.hash, loc.search, loc.key])
  useEffect(() => {
    const onHash = () => setTarget(targetFromUrl(ctx.step, window.location.hash, window.location.search))
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [ctx.step])

  useLayoutEffect(() => {
    if (target && targetIndex >= items.length - effLimit) document.getElementById(`tr-${target}`)?.scrollIntoView?.({ block: 'center' })
  }, [target, targetIndex, items.length, effLimit, loc.key])

  useLayoutEffect(() => {
    const el = scroller.current
    if (live && stick && el && !target) el.scrollTop = el.scrollHeight
  }, [items.length, live, stick, target])

  const jump = () => {
    const el = scroller.current
    if (el) el.scrollTo({ top: el.scrollHeight, behavior: 'auto' })
    setStick(true)
  }

  return (
    <div className="relative">
      <div ref={scroller} onScroll={onScroll} data-testid="trace-scroller" tabIndex={0} aria-label="Trace entries" className="max-h-[min(70vh,640px)] overflow-y-auto rounded-lg border bg-background p-2.5 outline-none focus-visible:ring-2 focus-visible:ring-ring/50">
        {hidden > 0 && (
          <div className="pb-2.5 text-center">
            <Button variant="outline" size="xs" onClick={() => setLimit(effLimit + PAGE_SIZE)}>Show {Math.min(PAGE_SIZE, hidden)} earlier of {hidden}</Button>
          </div>
        )}
        {missing && <p role="status" data-testid="trace-target-missing" className="pb-2.5 text-center text-xs text-muted-foreground">Entry tr:{target} is not in this view (another step, or hidden by the filter).</p>}
        <ol>
          {shown.map((it) => (
            <ItemRow key={it.type === 'tool' ? it.use.seq : it.entry.seq} item={it} ctx={tctx} running={running} />
          ))}
        </ol>
        {live && <p className="flex items-center gap-1.5 pt-2 pl-1 text-xs text-muted-foreground"><LoaderCircleIcon className="size-3 animate-spin motion-reduce:animate-none" aria-hidden />Working…</p>}
      </div>
      {live && !stick && (
        <Button size="sm" onClick={jump} className="absolute bottom-3 left-1/2 -translate-x-1/2 shadow-md">
          <ArrowDownIcon /> Jump to latest
        </Button>
      )}
    </div>
  )
}

export function TraceView({ ticket, seq, step, running, start, lineHint, agent = null }: { ticket: string; seq: number; step: string; running: boolean; start: string | null; lineHint: number; agent?: number | null }) {
  const { entries, loading, error, reload } = useTrace(ticket, seq, step, running, lineHint, agent)
  const [filter, setFilter] = useState<TraceFilter>('all')
  const [query, setQuery] = useState('')
  const all = useMemo(() => groupTrace(entries), [entries])
  const counts = useMemo(() => filterCounts(all), [all])
  const items = useMemo(() => filterItems(all, filter, query), [all, filter, query])
  const ctx = useMemo(() => ({ ticket, seq, step, start, agent }), [ticket, seq, step, start, agent])
  const filtering = filter !== 'all' || query.trim() !== ''

  if (loading && entries.length === 0) return <div className="space-y-2" aria-busy="true" aria-label="Loading trace"><Skeleton className="h-8 w-full" /><Skeleton className="h-24 w-full" /></div>
  if (error && entries.length === 0) return <p className="text-sm text-status-fail-text">Could not load the trace. <button className="underline" onClick={reload}>Retry</button></p>
  if (entries.length === 0) return <p className="py-6 text-center text-sm text-muted-foreground">{running ? 'No trace yet. Waiting for the agent…' : 'No trace yet'}</p>

  return (
    <div className="space-y-2.5" data-testid="trace-view">
      <div className="flex flex-wrap items-center gap-2">
        <div role="group" aria-label="Filter trace" className="inline-flex rounded-lg bg-muted p-0.5">
          {FILTERS.map((f) => (
            <button
              key={f.id}
              type="button"
              aria-pressed={filter === f.id}
              onClick={() => setFilter(f.id)}
              className={cn('inline-flex h-6 items-center gap-1 rounded-md px-2 text-xs font-medium text-foreground/60 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50', filter === f.id && 'bg-background text-foreground shadow-sm')}
            >
              {f.label}
              <span className={cn('font-mono text-[10px] tabular-nums', f.id === 'errors' && counts.errors > 0 ? 'text-status-fail-text' : 'text-muted-foreground')}>{counts[f.id]}</span>
            </button>
          ))}
        </div>
        <div className="relative min-w-40 flex-1">
          <SearchIcon className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search trace" aria-label="Search trace" className="h-7 pl-7 text-xs" />
        </div>
      </div>
      {items.length === 0 ? (
        <p className="py-6 text-center text-sm text-muted-foreground">{filtering ? 'No entries match.' : 'No trace yet'}</p>
      ) : (
        <TraceList items={items} ctx={ctx} running={running} live={running && !filtering} />
      )}
    </div>
  )
}
