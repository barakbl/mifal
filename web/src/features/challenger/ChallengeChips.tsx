import { BarChart3Icon, CheckIcon, FlaskConicalIcon, LoaderCircleIcon, TriangleAlertIcon, XIcon } from 'lucide-react'
import type { ChallengeCardFactCheck } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { costChip, EVIDENCE_LABEL } from './lib'

const CHIP = 'inline-flex max-w-full items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium whitespace-nowrap'

/** Fact check results in Knowledge's colors: holds is blue, flipped red, error red and dashed, running quiet. */
const FACT: Record<string, { label: string; tone: string; Icon: typeof CheckIcon; spin?: boolean }> = {
  holds: { label: 'holds', tone: 'border-blue-300 bg-blue-50 text-blue-700 dark:border-blue-500/40 dark:bg-blue-500/10 dark:text-blue-300', Icon: CheckIcon },
  flipped: { label: 'flipped', tone: 'border-red-300 bg-red-50 text-red-700 dark:border-red-500/40 dark:bg-red-500/10 dark:text-red-300', Icon: XIcon },
  error: { label: 'error', tone: 'border-dashed border-red-300 bg-red-50 text-red-700 dark:border-red-500/40 dark:bg-red-500/10 dark:text-red-300', Icon: TriangleAlertIcon },
  timeout: { label: 'error', tone: 'border-dashed border-red-300 bg-red-50 text-red-700 dark:border-red-500/40 dark:bg-red-500/10 dark:text-red-300', Icon: TriangleAlertIcon },
  running: { label: 'running', tone: 'border-border bg-muted/50 text-muted-foreground', Icon: LoaderCircleIcon, spin: true },
}

/**
 * #1312 D8: the one evidence chip of card, drawer, Inbox and Daily: "Data · n=87", or, for a card with a linked fact check,
 * "Fact check · holds / flipped / error / running". A card without a fact check never says "Fact check".
 */
export function EvidenceChip({ level, count, factCheck }: { level: number; count: number; factCheck?: Pick<ChallengeCardFactCheck, 'result'> | null }) {
  if (factCheck) {
    const f = FACT[factCheck.result] ?? FACT.error
    return (
      <span data-testid="chip-evidence" data-kind="fact-check" data-result={factCheck.result} className={cn(CHIP, f.tone)}>
        <f.Icon className={cn('size-3', f.spin && 'animate-spin')} aria-hidden />
        Fact check · {f.label}
      </span>
    )
  }
  const Icon = level >= 3 ? FlaskConicalIcon : BarChart3Icon
  const name = level >= 3 ? EVIDENCE_LABEL[3] : EVIDENCE_LABEL[1]
  return (
    <span data-testid="chip-evidence" data-kind="data" className={cn(CHIP, 'border-border bg-muted/40')}>
      <Icon className="size-3" aria-hidden />
      {name}{count > 0 ? ` · n=${count}` : ''}
    </span>
  )
}

/**
 * #1312 D9: what the problem costs today: "$38.40/wk" filled when measured, "≈$46.20/wk est." dashed when estimated, and
 * "cost not known yet" in italics when there is no number (every real card today).
 */
export function CostChip({ amount, unit }: { amount: number | null; unit: string }) {
  const { kind, text } = costChip({ cost_amount: amount, cost_unit: unit })
  if (kind === 'unknown') return <span data-testid="chip-cost" data-basis="unknown" className="text-xs text-muted-foreground italic">{text}</span>
  return (
    <span
      data-testid="chip-cost" data-basis={kind}
      className={cn(CHIP, 'tabular-nums', kind === 'measured' ? 'border-foreground bg-foreground text-background' : 'border-dashed border-muted-foreground/70')}
    >
      {text}
    </span>
  )
}
