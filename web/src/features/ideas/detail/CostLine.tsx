/** What the model calls for this idea cost in total (zero until Grill, Review or Chat run). */
export function CostLine({ usd }: { usd: number }) {
  return <p data-testid="idea-cost" className="text-sm text-muted-foreground">Total cost <span className="font-medium text-foreground tabular-nums">${usd.toFixed(2)}</span></p>
}
