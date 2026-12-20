import { useState } from 'react'
import { CheckCircle2Icon, LinkIcon, LoaderCircleIcon, ShieldCheckIcon, TriangleAlertIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import type { Idea, IdeaReview, ReviewFinding, ReviewLevel } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useAddLink } from '../hooks'
import { ACTION_BTN } from '../detail/touch'
import { AiSurface } from './AiSurface'
import { approx, DEFAULT_ESTIMATES, NO_COST_CAP, usd } from './format'
import { useApplyReview, useEstimates, useLastReview, useRunReview } from './hooks'

const STEPS = ['Reading the brief and files', 'Searching the code and tickets', 'Checking brain notes and other ideas', 'Writing findings']
const KIND = { overlap: 'Overlap', code: 'In the code', missing: 'Missing' } as const
const LEVEL_TONE: Record<ReviewLevel, string> = {
  low: 'text-emerald-700 dark:text-emerald-300',
  medium: 'text-amber-700 dark:text-amber-300',
  high: 'text-red-700 dark:text-red-300',
}
// For Value a high level is good news and for Effort and Risk it is not, so the tone follows what the tile measures.
const TONE_FLIP = { value: { low: 'high', medium: 'medium', high: 'low' }, effort: { low: 'low', medium: 'medium', high: 'high' }, risk: { low: 'low', medium: 'medium', high: 'high' } } as const

function Tile({ name, kind, score }: { name: string; kind: 'value' | 'effort' | 'risk'; score: IdeaReview['value'] }) {
  return (
    <div data-testid={`score-${kind}`} className="rounded-xl border p-3">
      <p className="text-xs text-muted-foreground">{name}</p>
      <p className={cn('text-lg font-semibold capitalize', LEVEL_TONE[TONE_FLIP[kind][score.level]])}>{score.level}</p>
      <p className="text-xs break-words text-muted-foreground">{score.why}</p>
    </div>
  )
}

function FindingRow({ f, checked, onToggle, linked, onLink, linking, disabled }: {
  f: ReviewFinding; checked: boolean; onToggle: () => void; linked: boolean; onLink: () => void; linking: boolean; disabled: boolean
}) {
  return (
    <li data-testid={`finding-${f.id}`} className="rounded-xl border p-3">
      <label className="flex min-h-11 cursor-pointer items-start gap-3">
        <input type="checkbox" className="mt-1 size-4" checked={checked} disabled={disabled} onChange={onToggle} />
        <span className="min-w-0 flex-1">
          <span className="block text-xs font-medium text-muted-foreground">{KIND[f.kind]}</span>
          <span className="block font-medium break-words">{f.title}</span>
          {f.body && <span className="block text-sm break-words text-muted-foreground">{f.body}</span>}
        </span>
      </label>
      {f.kind === 'overlap' && f.target && (
        <div className="mt-2 flex flex-wrap items-center gap-2 pl-7 text-sm">
          <span className="text-muted-foreground">{f.target.label}</span>
          <Button type="button" variant="outline" className="h-11 gap-1.5 px-3 md:h-9" disabled={linked || linking} onClick={onLink}>
            <LinkIcon aria-hidden />{linked ? 'Linked' : 'Link them'}
          </Button>
        </div>
      )}
    </li>
  )
}

/** Review: one click runs one model call that judges value, effort and risk and lists findings (overlaps with tickets,
 *  ideas and brain notes among them). The findings you tick are added to the brief; nothing is added before that click. */
export function ReviewPanel({ idea, onClose }: { idea: Idea; onClose: () => void }) {
  const estimates = useEstimates().data ?? DEFAULT_ESTIMATES
  const last = useLastReview(idea.id)
  const run = useRunReview(idea.id)
  const apply = useApplyReview(idea.id)
  const link = useAddLink(idea.id)
  const [sel, setSel] = useState<Set<string> | null>(null)
  const review = run.isPending ? null : (last.data ?? null)
  const picked = sel ?? new Set((review?.findings ?? []).map((f) => f.id))
  const toggle = (id: string) => { const n = new Set(picked); if (n.has(id)) n.delete(id); else n.add(id); setSel(n) }
  const isLinked = (f: ReviewFinding) => !!f.target && !!idea.links?.some((l) => l.kind === f.target!.kind && l.target === f.target!.ref)
  const again = () => { setSel(null); run.reset(); run.mutate() }
  const applied = review?.applied_version != null
  const error = run.error ?? apply.error ?? link.error

  let footer: React.ReactNode
  if (run.isPending) {
    footer = <div className="flex items-center gap-3"><Button type="button" variant="outline" className={ACTION_BTN} onClick={onClose}>Close</Button><p className="text-xs text-muted-foreground">Closing does not stop it: the review finishes and is saved.</p></div>
  } else if (run.isError) {
    footer = <Button type="button" className={cn(ACTION_BTN, 'w-full')} onClick={again}>Try again · {approx(estimates.review)}</Button>
  } else if (!review) {
    footer = (
      <div className="flex flex-col gap-2">
        <Button type="button" className={cn(ACTION_BTN, 'w-full')} disabled={last.isLoading} onClick={again}><ShieldCheckIcon aria-hidden />Run review · {approx(estimates.review)}</Button>
        <p className="text-xs text-muted-foreground">{NO_COST_CAP}</p>
      </div>
    )
  } else if (applied) {
    footer = (
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="outline" className={ACTION_BTN} onClick={again}>Review again · {approx(estimates.review)}</Button>
        <Button type="button" className={cn(ACTION_BTN, 'ml-auto')} onClick={onClose}>Done</Button>
      </div>
    )
  } else {
    footer = (
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-xs text-muted-foreground tabular-nums">Review cost {usd(review.cost_usd)} · {new Date(review.created_at).toLocaleDateString()}</p>
        <Button type="button" className={cn(ACTION_BTN, 'ml-auto')} disabled={picked.size === 0 || apply.isPending} onClick={() => apply.mutate([...picked])}>Apply {picked.size} to the brief</Button>
      </div>
    )
  }

  return (
    <AiSurface kind="sheet" testId="review-panel" title="Review" description="Value, effort, risk, and what overlaps." onClose={onClose} footer={footer}>
      {run.isPending ? (
        <div role="status" aria-live="polite" data-testid="review-running" className="flex flex-col gap-4">
          <p className="flex items-center gap-2 font-medium"><LoaderCircleIcon className="size-4 animate-spin" aria-hidden />Reviewing…</p>
          <ol className="space-y-2 text-sm text-muted-foreground">{STEPS.map((s) => <li key={s}>{s}</li>)}</ol>
          <p className="text-xs text-muted-foreground">Expected about {approx(estimates.review)}; the real cost is shown when it ends.</p>
        </div>
      ) : run.isError ? (
        <div role="alert" data-testid="review-failed" className="flex items-start gap-2 rounded-xl border border-red-300 bg-red-50 p-3 text-sm dark:border-red-800/60 dark:bg-red-950/30">
          <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-red-600" aria-hidden />
          <div className="min-w-0"><p className="font-medium">The review failed</p><p className="break-words">{run.error.message}</p></div>
        </div>
      ) : last.isError ? (
        <p role="alert" className="text-sm text-destructive">{last.error.message}</p>
      ) : !review ? (
        <p className="text-sm">A review reads the brief, the files, the code, the open tickets, the brain notes and your other ideas, then tells you what it is worth, what it takes, what could go wrong and what it overlaps. It does not change anything until you apply findings.</p>
      ) : (
        <div className="flex flex-col gap-4" data-testid="review-findings">
          {applied && (
            <div role="status" data-testid="review-applied" className="flex items-start gap-2 rounded-xl border border-emerald-300 bg-emerald-50 p-3 text-sm dark:border-emerald-800/60 dark:bg-emerald-950/30">
              <CheckCircle2Icon className="mt-0.5 size-4 shrink-0 text-emerald-600" aria-hidden />
              <div><p className="font-medium">Applied to the brief: v{review.applied_version}</p><p className="text-muted-foreground">{review.applied_ids.length} {review.applied_ids.length === 1 ? 'finding' : 'findings'} added · review cost {usd(review.cost_usd)}</p></div>
            </div>
          )}
          <div className="grid gap-2 sm:grid-cols-3">
            <Tile name="Value" kind="value" score={review.value} />
            <Tile name="Effort" kind="effort" score={review.effort} />
            <Tile name="Risk" kind="risk" score={review.risk} />
          </div>
          {review.findings.length === 0 ? <p className="text-sm">No findings: nothing overlaps and nothing is missing.</p> : (
            <ul className="flex flex-col gap-2" aria-label="Findings">
              {review.findings.map((f) => (
                <FindingRow key={f.id} f={f} checked={applied ? review.applied_ids.includes(f.id) : picked.has(f.id)} disabled={applied} onToggle={() => toggle(f.id)}
                  linked={isLinked(f)} linking={link.isPending} onLink={() => f.target && link.mutate({ kind: f.target.kind, target: f.target.ref })} />
              ))}
            </ul>
          )}
        </div>
      )}
      {!run.isError && error && <p role="alert" className="mt-3 text-sm text-destructive">{error.message}</p>}
    </AiSurface>
  )
}
