import { Hint } from '@/components/hint'

const KINDS: Record<string, string> = { grill: 'Grill', review: 'Review', chat: 'Chat' }

/** What the model calls for this idea cost in total ("$1.63 total"; zero until Grill, Review or Chat run), and per tool on hover. */
export function CostLine({ usd, byKind }: { usd: number; byKind?: Record<string, number> }) {
  const parts = Object.entries(byKind ?? {}).filter(([k, v]) => KINDS[k] && v > 0).map(([k, v]) => `${KINDS[k]} $${v.toFixed(2)}`)
  const chip = (
    <span data-testid="idea-cost" className="inline-flex h-8 items-center rounded-full border bg-background px-3 text-sm text-muted-foreground tabular-nums max-md:h-11">
      ${usd.toFixed(2)} total
      {parts.length > 0 && <span data-testid="idea-cost-kinds" className="sr-only"> · {parts.join(' · ')}</span>}
    </span>
  )
  return parts.length > 0 ? <Hint text={parts.join(' · ')}>{chip}</Hint> : chip
}
