import { ChevronDownIcon } from 'lucide-react'
import { useState } from 'react'
import { Skeleton } from '@/components/ui/skeleton'
import { PanelEmpty, SegToggle } from '@/features/dashboard/PanelShell'
import { LoadError } from '@/features/settings/layout'
import { formatCost, formatRelative } from '@/lib/format-run'
import { SKILL_USAGE_RANGES, type SkillUsageBucket, type SkillUsageItem } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useSkillUsage } from './hooks'

const CHAT_TEXT: Record<string, string> = { run: 'Run chat', ticket: 'New ticket', workflow: 'Workflow editor', telegram: 'Telegram', followups: 'Follow-ups chat' }

function Buckets({ title, rows, label }: { title: string; rows: SkillUsageBucket[]; label: (k: string) => string }) {
  return (
    <div>
      <h4 className="mb-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">{title}</h4>
      {rows.length === 0 ? <p className="text-sm text-muted-foreground">Nothing.</p> : (
        <ul className="space-y-0.5 text-sm">
          {rows.map((b) => (
            <li key={b.key} className="flex items-baseline justify-between gap-3" data-testid="usage-bucket">
              <span className="min-w-0 truncate">{label(b.key)}</span>
              <span className="shrink-0 tabular-nums text-muted-foreground">{b.uses} {b.uses === 1 ? 'use' : 'uses'} · {formatCost(b.cost_usd)}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function Row({ item }: { item: SkillUsageItem }) {
  const [open, setOpen] = useState(false)
  const id = `usage-${item.skill_id}`
  return (
    <li className="rounded-xl border bg-card" data-testid="usage-row" data-skill={item.skill_id}>
      <button
        type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen((o) => !o)}
        className="flex w-full items-start gap-3 rounded-xl p-4 text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50 max-md:min-h-11"
      >
        <span className="min-w-0 flex-1">
          <span className="block font-medium break-words">{item.label}</span>
          <span className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-4">
            <Stat name="Uses" value={String(item.uses)} testid="usage-uses" />
            <Stat name="Last used" value={item.last_used ? formatRelative(item.last_used) : 'Never'} testid="usage-last" />
            <Stat name="Total cost" value={formatCost(item.cost_usd)} testid="usage-total" />
            <Stat name="Per turn" value={item.avg_cost_usd == null ? '–' : formatCost(item.avg_cost_usd)} testid="usage-avg" />
          </span>
        </span>
        <ChevronDownIcon aria-hidden className={cn('mt-1 size-4 shrink-0 text-muted-foreground transition-transform', open && 'rotate-180')} />
      </button>
      {open && (
        <div id={id} className="grid gap-4 border-t p-4 sm:grid-cols-2" data-testid="usage-breakdown">
          <Buckets title="By repo" rows={item.by_repo} label={(k) => k || '(no repo)'} />
          <Buckets title="By chat type" rows={item.by_chat_type} label={(k) => CHAT_TEXT[k] ?? k} />
        </div>
      )}
    </li>
  )
}

function Stat({ name, value, testid }: { name: string; value: string; testid: string }) {
  return (
    <span className="flex flex-col">
      <span className="text-xs text-muted-foreground">{name}</span>
      <span className="tabular-nums" data-testid={testid}>{value}</span>
    </span>
  )
}

/** Usage and cost of the skills in chats, from `skill_usage`, over the last 7, 30 or 90 days. */
export function UsagePanel() {
  const [days, setDays] = useState<number>(30)
  const q = useSkillUsage(days, true)
  return (
    <section aria-labelledby="usage-h" className="space-y-4" data-testid="usage-panel">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="usage-h" className="text-base font-semibold">Usage and cost</h2>
          <p className="text-sm text-muted-foreground" data-testid="usage-total-line">
            {q.data ? `${q.data.uses} ${q.data.uses === 1 ? 'turn' : 'turns'} · ${formatCost(q.data.cost_usd)} in the last ${days} days` : `The last ${days} days`}
          </p>
        </div>
        <SegToggle
          label="Range" testid="usage-range" value={String(days)} onChange={(v) => setDays(Number(v))}
          options={SKILL_USAGE_RANGES.map((d) => ({ value: String(d), label: `${d} days` }))}
        />
      </div>
      {q.isError ? (
        <LoadError title="Could not load the usage" error={q.error} onRetry={() => void q.refetch()} retrying={q.isFetching} testId="usage-error" />
      ) : q.isPending ? (
        <div className="space-y-2" aria-busy="true" aria-label="Loading usage">{[0, 1].map((i) => <Skeleton key={i} className="h-24 w-full rounded-xl" />)}</div>
      ) : q.data.skills.length === 0 ? (
        <PanelEmpty testid="usage-empty">No skills yet.</PanelEmpty>
      ) : q.data.uses === 0 ? (
        <PanelEmpty testid="usage-empty">No skill turns in the last {days} days.</PanelEmpty>
      ) : (
        <ul className="space-y-2" data-testid="usage-list">{q.data.skills.map((s) => <Row key={s.skill_id} item={s} />)}</ul>
      )}
    </section>
  )
}
