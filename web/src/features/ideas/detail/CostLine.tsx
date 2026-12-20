const KINDS: Record<string, string> = { grill: 'Grill', review: 'Review', chat: 'Chat' }

/** What the model calls for this idea cost in total (zero until Grill, Review or Chat run), and per tool. */
export function CostLine({ usd, byKind }: { usd: number; byKind?: Record<string, number> }) {
  const parts = Object.entries(byKind ?? {}).filter(([k, v]) => KINDS[k] && v > 0)
  return (
    <p data-testid="idea-cost" className="text-sm text-muted-foreground">
      Total cost <span className="font-medium text-foreground tabular-nums">${usd.toFixed(2)}</span>
      {parts.length > 0 && <span data-testid="idea-cost-kinds"> · {parts.map(([k, v]) => `${KINDS[k]} $${v.toFixed(2)}`).join(' · ')}</span>}
    </p>
  )
}
