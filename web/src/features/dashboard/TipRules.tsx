import { LoaderCircleIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { TipRule, TipRuleEffect } from '@/lib/api/types'
import { effectText, MAX_RULES } from './tipLib'
import { useRuleActions } from './tipHooks'

/** The rules the owner accepted for this repo: the Planner reads them when it gives a tip. */
export function TipRules({ repo, rules, effects }: { repo: string; rules: TipRule[]; effects: TipRuleEffect[] }) {
  const { remove } = useRuleActions(repo)
  return (
    <section data-testid="tip-rules" aria-label="Accepted rules" className="space-y-2">
      <h3 className="text-sm font-medium">Rules the Planner reads <span className="text-muted-foreground">· {rules.length} of {MAX_RULES}</span></h3>
      {rules.length === 0 ? (
        <p className="text-sm text-muted-foreground" data-testid="tip-rules-empty">No rules yet. A rule you accept from a post-mortem is added to the Planner’s instructions for the tip, in this repo only.</p>
      ) : (
        <ul className="space-y-2">
          {rules.map((r) => {
            const e = effects.find((x) => x.rule_id === r.id)
            return (
              <li key={r.id} data-testid="tip-rule" data-status={e?.status ?? 'not_enough'} className="flex min-w-0 flex-col gap-2 rounded-lg border bg-background/40 p-3 sm:flex-row sm:items-start sm:justify-between">
                <div className="min-w-0">
                  <p className="break-words text-sm font-medium">{r.text}</p>
                  {r.pattern && <p className="text-xs text-muted-foreground">From: {r.pattern}</p>}
                  <p className="mt-1 text-xs" data-testid="tip-rule-effect">{effectText(e)}</p>
                </div>
                <Button type="button" size="sm" variant="outline" data-testid="tip-rule-remove" className="max-md:min-h-11 sm:shrink-0" disabled={remove.isPending} aria-label={`Remove the rule: ${r.text}`} onClick={() => remove.mutate(r.id)}>
                  {remove.isPending && remove.variables === r.id && <LoaderCircleIcon aria-hidden className="animate-spin" />}Remove
                </Button>
              </li>
            )
          })}
        </ul>
      )}
      {remove.error && <p role="alert" className="text-sm text-status-fail-text">{remove.error instanceof Error ? remove.error.message : 'Could not remove the rule.'}</p>}
    </section>
  )
}
