import { Hint } from '@/components/hint'
import { ArrowDownRightIcon, ArrowUpRightIcon, InfoIcon, MinusIcon, SparklesIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { Skeleton } from '@/components/ui/skeleton'
import type { DashboardResponse } from '@/lib/api/types'
import { formatCost, formatDuration, formatTokens } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { delta, deltaLabel, deltaPoints, formatPct, successBreakdown, tokenSplit, totalTokens, type Delta } from './lib/kpi'
import { Sparkline } from './Sparkline'

export function DeltaChip({ d, what, className }: { d: Delta; what: string; className?: string }) {
  const Icon = d.dir === 'up' ? ArrowUpRightIcon : d.dir === 'down' ? ArrowDownRightIcon : MinusIcon
  return (
    <Hint text={"Against the previous window of the same length"}><span
      data-testid="kpi-delta"
      data-tone={d.tone}
      data-dir={d.dir}
      aria-label={deltaLabel(d, what)}
      className={cn(
        'inline-flex h-5 shrink-0 items-center gap-0.5 whitespace-nowrap rounded-full px-1.5 text-[11px] font-medium tabular-nums',
        d.tone === 'good' && 'bg-status-ok/12 text-foreground [&_svg]:text-status-ok-text',
        d.tone === 'bad' && 'bg-status-fail/12 text-foreground [&_svg]:text-status-fail-text',
        d.tone === 'neutral' && 'bg-muted text-muted-foreground',
        className,
      )}
    >
      {d.dir !== 'none' && d.dir !== 'new' && <Icon aria-hidden className="size-3" />}
      {d.text}
    </span></Hint>
  )
}

function Tile({ label, children, testid, hint }: { label: string; children: ReactNode; testid: string; hint?: ReactNode }) {
  return (
    <section data-testid={testid} aria-label={label} className="flex min-w-0 flex-col gap-2 rounded-xl border bg-card p-3 sm:p-4">
      <div className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
        <span className="truncate">{label}</span>
        {hint}
      </div>
      {children}
    </section>
  )
}

const Big = ({ children, className }: { children: ReactNode; className?: string }) => (
  <span className={cn('text-2xl font-semibold leading-none tracking-tight tabular-nums sm:text-[1.75rem]', className)}>{children}</span>
)

const TOKEN_BG = { input: 'bg-chart-1', output: 'bg-chart-2', cache_write: 'bg-chart-3', cache_read: 'bg-chart-5' } as const

function LiveTile({ data }: { data: DashboardResponse }) {
  const { running, queued, waiting } = data.kpis.live
  const total = running + queued + waiting
  return (
    <Tile label="Live now" testid="kpi-live">
      <div className="flex items-center gap-2">
        {running > 0 && (
          <span aria-hidden className="relative inline-flex size-2.5">
            <span className="absolute inset-0 rounded-full bg-status-active opacity-60 motion-safe:animate-ping" />
            <span className="relative size-2.5 rounded-full bg-status-active" />
          </span>
        )}
        <Big>{total}</Big>
      </div>
      <ul className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-muted-foreground tabular-nums">
        <li><span className="font-medium text-foreground">{running}</span> running</li>
        <li><span className="font-medium text-foreground">{queued}</span> queued</li>
        <li><span className={cn('font-medium', waiting > 0 ? 'text-brand' : 'text-foreground')}>{waiting}</span> waiting for you</li>
      </ul>
    </Tile>
  )
}

function RunsTile({ data }: { data: DashboardResponse }) {
  const { current: c, previous: p } = data.kpis
  const d = deltaPoints(c.success_pct, p.success_pct, 'up')
  const series = data.series.map((s) => s.succeeded + s.failed + s.cancelled + s.other)
  return (
    <Tile label="Runs · success" testid="kpi-runs">
      <div className="flex flex-wrap items-end justify-between gap-x-2 gap-y-1.5">
        <Tooltip>
          <TooltipTrigger render={<button type="button" className="grid min-w-0 grid-flow-col content-center items-baseline justify-start gap-2 rounded-md outline-none focus-visible:ring-2 focus-visible:ring-ring" aria-label={`${c.finished} runs finished, ${formatPct(c.success_pct)} success. ${successBreakdown(c)}`} />}>
            <Big>{c.finished}</Big>
            <span className="text-sm font-medium text-muted-foreground tabular-nums" data-testid="kpi-success">{formatPct(c.success_pct)} ok</span>
          </TooltipTrigger>
          <TooltipContent data-testid="kpi-runs-breakdown">{successBreakdown(c)}</TooltipContent>
        </Tooltip>
        <DeltaChip d={d} what="Success rate" />
      </div>
      <Sparkline values={series} label="Runs per day" />
    </Tile>
  )
}

function CostTile({ data }: { data: DashboardResponse }) {
  const { current: c, previous: p } = data.kpis
  const d = delta(c.cost_usd, p.cost_usd, 'down')
  const split = tokenSplit(c.tokens)
  const total = totalTokens(c.tokens)
  const subscription = c.billing_subscription > 0
  return (
    <Tile
      label="Cost (API-equivalent)"
      testid="kpi-cost"
      hint={
        <Tooltip>
          <TooltipTrigger render={<button type="button" aria-label="About this cost" className="rounded-full outline-none focus-visible:ring-2 focus-visible:ring-ring" />}>
            <InfoIcon aria-hidden className="size-3.5" />
          </TooltipTrigger>
          <TooltipContent>What these runs would cost at API prices. Runs on a subscription were not billed per token.</TooltipContent>
        </Tooltip>
      }
    >
      <div className="flex flex-wrap items-end justify-between gap-x-2 gap-y-1.5">
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1">
          <Big>{formatCost(c.cost_usd)}</Big>
          {subscription && (
            <Hint text={`${c.billing_subscription} run${c.billing_subscription === 1 ? '' : 's'} on a subscription`}><span data-testid="kpi-subscription" className="inline-flex items-center gap-1 rounded-full bg-brand/10 px-1.5 py-0.5 text-[10.5px] font-medium text-brand">
              <SparklesIcon aria-hidden className="size-3" /> <span className="max-sm:sr-only">subscription</span>
            </span></Hint>
          )}
        </div>
        <DeltaChip d={d} what="Cost" />
      </div>
      <Hint className="w-full py-1.5" text={split.map((s) => `${s.label} ${formatTokens(s.value)}`).join(' · ')}>
        <div
          role="img"
          aria-label={`${formatTokens(total)} tokens: ${split.map((s) => `${s.label} ${formatTokens(s.value)}`).join(', ')}`}
          className="flex h-1.5 w-full overflow-hidden rounded-full bg-muted"
        >
          {split.map((s) => <span key={s.key} className={TOKEN_BG[s.key]} style={{ width: `${s.pct}%` }} />)}
        </div>
      </Hint>
      <Sparkline values={data.series.map((s) => s.cost_usd)} label="Cost per day" />
    </Tile>
  )
}

function MergeTile({ data }: { data: DashboardResponse }) {
  const { current: c, previous: p } = data.kpis
  return (
    <Tile label="Merge rate · lead time" testid="kpi-merge">
      <div className="flex flex-wrap items-end justify-between gap-x-2 gap-y-1.5">
        <Big>{formatPct(c.merge_rate_pct)}</Big>
        <DeltaChip d={deltaPoints(c.merge_rate_pct, p.merge_rate_pct, 'up')} what="Merge rate" />
      </div>
      <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1.5 text-xs text-muted-foreground">
        <span className="tabular-nums"><span className="font-medium text-foreground">{formatDuration(c.median_lead_time_ms)}</span> median lead time</span>
        <DeltaChip d={delta(c.median_lead_time_ms, p.median_lead_time_ms, 'down')} what="Median lead time" />
      </div>
    </Tile>
  )
}

export function KpiRow({ data }: { data: DashboardResponse }) {
  return (
    <div data-testid="kpi-row" className="grid grid-cols-2 gap-2.5 sm:gap-3 xl:grid-cols-4">
      <LiveTile data={data} />
      <RunsTile data={data} />
      <CostTile data={data} />
      <MergeTile data={data} />
    </div>
  )
}

export function KpiSkeleton() {
  return (
    <div data-testid="kpi-skeleton" aria-busy="true" aria-label="Loading numbers" className="grid grid-cols-2 gap-2.5 sm:gap-3 xl:grid-cols-4">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="flex flex-col gap-3 rounded-xl border bg-card p-3 sm:p-4">
          <Skeleton className="h-3 w-24" />
          <Skeleton className="h-7 w-20" />
          <Skeleton className="h-7 w-full" />
        </div>
      ))}
    </div>
  )
}
