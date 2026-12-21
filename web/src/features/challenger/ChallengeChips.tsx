import { BarChart3Icon, FlaskConicalIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import { costLabel, EVIDENCE_LABEL, isMoneyUnit } from './lib'

/** Where the claim comes from: numbers of runs (level 1) or a fact check (2) / replay (3), with how many pieces of evidence. */
export function EvidenceChip({ level, count }: { level: number; count: number }) {
  const Icon = level >= 2 ? FlaskConicalIcon : BarChart3Icon
  return (
    <span data-testid="chip-evidence" className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium">
      <Icon className="size-3" aria-hidden />
      {EVIDENCE_LABEL[level] ?? `Level ${level}`}{count > 0 ? ` · ${count} ${count === 1 ? 'item' : 'items'}` : ''}
    </span>
  )
}

/**
 * What the problem costs today. A dollar amount a card measured from runs is solid; any other unit, or no amount yet, is
 * an estimate: dashed, with "est.", so a measured and an estimated number are never read as one kind.
 */
export function CostChip({ amount, unit }: { amount: number | null; unit: string }) {
  const measured = amount != null && isMoneyUnit(unit)
  const text = costLabel({ cost_amount: amount, cost_unit: unit })
  return (
    <span
      data-testid="chip-cost" data-basis={measured ? 'measured' : 'estimated'}
      className={cn('inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium tabular-nums', measured ? 'border border-foreground bg-foreground text-background' : 'border border-dashed border-muted-foreground/70')}
    >
      {measured ? text : amount == null ? `${text} · est.` : `≈ ${text} est.`}
    </span>
  )
}
