import { FlaskConicalIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { formatLabDate, verdictName } from '@/features/lab/lib'
import { resultWords } from '@/features/lab/result'
import { formatCost } from '@/lib/format-run'
import type { AttentionItem } from '@/lib/api/types'
import { cn } from '@/lib/utils'

/** "Clear difference" -> "clear difference"; only the first letter goes down, so "Leaning to B" keeps its B. */
const lowerFirst = (s: string) => s.charAt(0).toLowerCase() + s.slice(1)

/** The headline and the muted note of a Lab entry (#1424): the words come from the Lab page's own helpers. */
function words(item: AttentionItem): { headline: string; note: string } {
  const lab = item.lab
  if (!lab) return { headline: item.title, note: '' }
  if (item.action === 'review_experiment') {
    return {
      headline: lab.budget_usd == null ? 'Waits for your approval' : `Waits for your approval, up to ${formatCost(lab.budget_usd)}`,
      note: 'Nothing is spent until you sign.',
    }
  }
  const name = lab.verdict ? lowerFirst(verdictName(lab.verdict, lab.result)) : 'ended'
  const reason = lab.result?.verdict
    ? resultWords({ change: lab.change, sides: null, min_difference: lab.min_difference, self_check: '', measure: lab.measure }, lab.result).reason
    : ''
  const cost = ` It cost ${formatCost(lab.spent_usd)}.`
  return { headline: lab.verdict ? `Verdict: ${name}` : 'Ended', note: reason ? `${reason}${cost}` : cost.trim() }
}

/** A Lab experiment that waits for the owner: the app's card row, with a solid button that opens the Lab page. */
export function LabRow({ item }: { item: AttentionItem; now: number }) {
  const lab = item.lab
  if (!lab) return null
  const when = item.since ? formatLabDate(item.since) : ''
  const { headline, note } = words(item)
  const label = item.action === 'review_experiment' ? 'Review and sign' : 'Read the verdict'
  return (
    <li data-testid="inbox-row" data-kind="lab" data-id={item.id} className={cn('flex flex-col gap-3 rounded-xl border bg-card p-3 shadow-[var(--shadow-card)] outline-none focus-visible:ring-3 focus-visible:ring-ring/50 sm:flex-row sm:items-center sm:p-4')}>
      <div className="flex min-w-0 flex-1 items-start gap-3">
        <FlaskConicalIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-brand" />
        <div className="min-w-0 flex-1">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
            <span data-testid="inbox-kind">{`Lab, experiment ${lab.experiment_id}${when ? ` · ${when}` : ''}`}</span>
            <span data-testid="inbox-repo" className="inline-flex h-[18px] max-w-full items-center rounded-full bg-muted px-1.5 text-xs font-medium text-foreground/80"><span title={item.repo_name} className="truncate">{item.repo_name}</span></span>
          </p>
          <p data-testid="inbox-title" className="mt-0.5 min-w-0 break-words text-sm font-semibold">{headline}</p>
          <p data-testid="inbox-question" className="mt-0.5 break-words text-sm">{lab.question}</p>
          {note && <p data-testid="inbox-summary" className="mt-0.5 text-sm text-muted-foreground">{note}</p>}
        </div>
      </div>
      <div className="shrink-0 sm:pl-0">
        <Button className="self-start sm:self-auto" nativeButton={false} render={<Link to={item.link} data-testid="inbox-action" aria-label={`${label}: experiment ${lab.experiment_id}`} />}>
          {label}
        </Button>
      </div>
    </li>
  )
}
