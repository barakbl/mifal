import { useState } from 'react'
import { Link } from 'react-router'
import { AlertTriangleIcon, UserIcon } from 'lucide-react'
import { Skeleton } from '@/components/ui/skeleton'
import type { ContextReport, HiddenItem } from '@/lib/api/types'
import { formatTokens } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { SectionLabel } from './common'
import { useStepContext } from './hooks'
import { chartPoints, formatK, personalItems, startingSegments, warningLabel, type Segment } from './lib/context'

const COLORS = ['bg-node-agent', 'bg-status-active', 'bg-status-ok', 'bg-brand', 'bg-status-warn', 'bg-chart-1', 'bg-chart-2', 'bg-chart-3', 'bg-chart-4', 'bg-chart-5']

function segmentColor(s: Segment, i: number): string {
  if (s.kind === 'preset') return 'bg-muted-foreground/40'
  if (s.kind === 'personal') return 'bg-status-warn'
  return COLORS[i % COLORS.length]
}

export function ContextWarnings({ warnings, className }: { warnings: ContextReport['warnings']; className?: string }) {
  if (warnings.length === 0) return null
  return (
    <ul className={cn('flex flex-wrap gap-1.5', className)} data-testid="context-warnings" aria-label="Context warnings">
      {warnings.map((w, i) => (
        <li key={i} aria-label={w.message} className="inline-flex items-center gap-1 rounded-full border border-status-warn/35 bg-status-warn/8 px-2 py-0.5 text-[11px] text-status-warn-text">
          <AlertTriangleIcon className="size-3" aria-hidden />
          {warningLabel(w)}
        </li>
      ))}
    </ul>
  )
}

function StartingBar({ report, onOpenSection }: { report: ContextReport; onOpenSection: (id: string) => void }) {
  const segs = startingSegments(report)
  const total = segs.reduce((n, s) => n + s.tokens, 0)
  return (
    <section className="space-y-2" aria-label="Starting context">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <SectionLabel>Starting context</SectionLabel>
        <p className="text-xs text-muted-foreground tabular-nums" data-testid="context-start-total">
          {report.first_turn_tokens != null ? <>context size {formatTokens(report.first_turn_tokens)} on the first turn · </> : null}
          prompt about {formatTokens(report.prompt_tokens)} (estimate, {report.estimate})
        </p>
      </div>
      {/* one stacked bar from sm up; a list under it on a phone */}
      <div className="hidden h-6 w-full overflow-hidden rounded-md border sm:flex" data-testid="context-bar" role="group" aria-label="Starting context by source">
        {segs.map((s, i) => (
          <button
            key={s.key}
            type="button"
            disabled={!s.sectionId}
            onClick={() => s.sectionId && onOpenSection(s.sectionId)}
            aria-label={`${s.label}: ${s.tokens.toLocaleString()} tokens${s.sectionId ? '. Show in the prompt' : ''}`}
            style={{ width: `${Math.max((s.tokens / Math.max(total, 1)) * 100, 1)}%` }}
            className={cn('h-full min-w-px border-r border-background/70 outline-none last:border-r-0 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset', segmentColor(s, i), s.sectionId ? 'cursor-pointer hover:opacity-80' : 'cursor-default')}
          />
        ))}
      </div>
      <ul className="grid gap-1 sm:grid-cols-2" data-testid="context-legend">
        {segs.map((s, i) => (
          <li key={s.key}>
            <button
              type="button"
              disabled={!s.sectionId}
              data-testid="context-section"
              data-section={s.sectionId}
              onClick={() => s.sectionId && onOpenSection(s.sectionId)}
              className={cn('flex w-full items-center gap-2 rounded-md px-1.5 py-1 text-left text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring max-sm:min-h-11', s.sectionId && 'hover:bg-muted/60')}
            >
              <span aria-hidden className={cn('size-2.5 shrink-0 rounded-sm', segmentColor(s, i))} />
              <span className="min-w-0 flex-1 truncate" title={s.label}>{s.label}{s.cut ? ' (cut short)' : ''}</span>
              <span className="shrink-0 tabular-nums text-muted-foreground">{s.tokens.toLocaleString()}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Growth({ report }: { report: ContextReport }) {
  const pts = chartPoints(report)
  if (pts.length === 0) return <p className="text-sm text-muted-foreground" data-testid="context-no-turns">No per-turn usage was recorded for this step.</p>
  const line = pts.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ')
  const compactions = pts.filter((p) => p.compaction)
  return (
    <section className="space-y-1.5" aria-label="Context size per turn">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <SectionLabel>Growth</SectionLabel>
        <p className="text-xs text-muted-foreground tabular-nums" data-testid="context-peak">
          {pts.length} turns · from {formatK(pts[0].context)} to a peak of {formatK(report.peak_tokens)} (context size per turn)
          {compactions.length > 0 && ` · compacted ${compactions.length}×`}
        </p>
      </div>
      <svg viewBox="0 0 100 40" preserveAspectRatio="none" className="h-28 w-full rounded-md border bg-card text-brand" role="img" aria-label={`Context size by turn: ${formatK(pts[0].context)} at turn 1, peak ${formatK(report.peak_tokens)}${compactions.length ? `, compacted at turn ${compactions.map((c) => c.turn).join(', ')}` : ''}`} data-testid="context-growth">
        <path d={`${line} L${pts[pts.length - 1].x.toFixed(1)} 40 L${pts[0].x.toFixed(1)} 40 Z`} fill="currentColor" opacity="0.1" />
        <path d={line} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
        {compactions.map((c) => (
          <line key={c.turn} x1={c.x} x2={c.x} y1="0" y2="40" className="text-status-warn" stroke="currentColor" strokeWidth="1.5" strokeDasharray="3 2" vectorEffect="non-scaling-stroke" data-testid="context-compaction" />
        ))}
      </svg>
      <div className="flex justify-between text-[10px] text-muted-foreground tabular-nums" aria-hidden data-testid="context-growth-axis">
        <span>turn 1 · {formatK(pts[0].context)}</span>
        <span>turn {pts[pts.length - 1].turn} · {formatK(pts[pts.length - 1].context)}</span>
      </div>
    </section>
  )
}

function Heaviest({ report, stepId }: { report: ContextReport; stepId: string }) {
  if (report.heaviest.length === 0) return null
  return (
    <section className="space-y-1.5" aria-label="Heaviest tool results">
      <SectionLabel>Heaviest tool results</SectionLabel>
      <ol className="divide-y rounded-md border bg-card text-xs" data-testid="context-heaviest">
        {report.heaviest.map((w, i) => (
          <li key={`${w.seq}-${i}`} className="flex items-center gap-2 px-2.5 py-1.5 max-sm:min-h-11">
            <span className="max-w-[40%] shrink-0 truncate font-medium" title={w.tool}>{w.tool}</span>
            <span className="min-w-0 flex-1 truncate font-mono text-muted-foreground" aria-label={w.label} title={w.label}>{w.label || 'no label'}</span>
            <span className="shrink-0 tabular-nums">{w.tokens.toLocaleString()} tok</span>
            {w.entry_id ? (
              <Link to={{ search: `?tr=${w.entry_id}`, hash: `#step-${stepId}` }} data-testid="context-trace-link" className="shrink-0 rounded text-brand underline outline-none focus-visible:ring-2 focus-visible:ring-ring touch-target-inline">
                trace
              </Link>
            ) : w.seq != null ? <span className="shrink-0 text-muted-foreground">line {w.seq}</span> : null}
          </li>
        ))}
      </ol>
    </section>
  )
}

const ORIGIN_STYLE: Record<HiddenItem['origin'], string> = {
  repo: 'bg-status-ok/10 text-status-ok-text',
  mifal: 'bg-muted text-muted-foreground',
  personal: 'bg-status-warn/10 text-status-warn-text',
}

function Hidden({ report }: { report: ContextReport }) {
  const groups = ['tool', 'mcp_server', 'skill', 'command', 'plugin', 'agent', 'file'] as const
  const personal = personalItems(report)
  if (report.hidden.length === 0) return <p className="text-sm text-muted-foreground" data-testid="context-no-hidden">The session reported no tools, MCP servers or skills.</p>
  return (
    <section className="space-y-1.5" aria-label="Hidden context">
      <SectionLabel>What the session loaded</SectionLabel>
      <p className="text-xs text-muted-foreground">
        {report.model ?? 'model unknown'} · {report.tool_count} tools · preset {report.preset}
        {personal.length > 0 && <> · <span className="text-status-warn-text">{personal.length} personal</span></>}
      </p>
      <div className="space-y-2" data-testid="context-hidden">
        {groups.map((g) => {
          const items = report.hidden.filter((h) => h.kind === g)
          if (items.length === 0) return null
          return (
            <details key={g} open={items.some((i) => i.origin === 'personal' && g !== 'tool')} className="rounded-md border bg-card px-2.5 py-1.5">
              <summary className="cursor-pointer text-xs font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring">
                {g.replace('_', ' ')}s ({items.length})
              </summary>
              <ul className="mt-1.5 flex flex-wrap gap-1">
                {items.map((h) => (
                  <li key={`${h.kind}-${h.name}`} data-origin={h.origin} className={cn('inline-flex max-w-full items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[11px]', ORIGIN_STYLE[h.origin])}>
                    {h.origin === 'personal' && <UserIcon className="size-3 shrink-0" aria-hidden />}
                    <span className="truncate">{h.name}</span>
                    <span className="sr-only">({h.origin})</span>
                    <span aria-hidden className="shrink-0 text-[10px] uppercase opacity-70">{h.origin}</span>
                  </li>
                ))}
              </ul>
            </details>
          )
        })}
      </div>
    </section>
  )
}

/** The Context tab of an agent step (#714): the starting context by source, its growth, the heaviest results. */
export function ContextTab({ ticket, seq, stepId, running = false, onOpenSection }: { ticket: string; seq: number; stepId: string; running?: boolean; onOpenSection: (report: ContextReport, sectionId: string) => void }) {
  const q = useStepContext(ticket, seq, stepId, true, running ? 'running' : 'done')
  const [showAll, setShowAll] = useState(false)
  if (q.isPending) return <Skeleton className="h-32 w-full" aria-label="Loading" />
  if (q.isError) return <p className="text-sm text-muted-foreground">Could not load the context.</p>
  const report = q.data
  if (!report) return <p className="py-3 text-sm text-muted-foreground" data-testid="context-empty">{running ? 'The context appears when the step finishes.' : 'No context data for this run'}</p>
  return (
    <div className="space-y-4" data-testid="context-tab">
      {report.warnings.length > 0 && (
        <ul className="space-y-0.5 text-xs text-muted-foreground">
          {(showAll ? report.warnings : report.warnings.slice(0, 3)).map((w, i) => <li key={i}>{w.message}</li>)}
          {report.warnings.length > 3 && !showAll && <li><button className="rounded px-1 py-1 underline outline-none focus-visible:ring-2 focus-visible:ring-ring" onClick={() => setShowAll(true)}>Show all {report.warnings.length}</button></li>}
        </ul>
      )}
      <StartingBar report={report} onOpenSection={(id) => onOpenSection(report, id)} />
      <Growth report={report} />
      <Heaviest report={report} stepId={stepId} />
      <Hidden report={report} />
    </div>
  )
}
