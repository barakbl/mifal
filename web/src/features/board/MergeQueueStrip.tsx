import { Hint } from '@/components/hint'
import { ChevronDownIcon, GitMergeIcon } from 'lucide-react'
import { useState } from 'react'
import type { BoardCard } from '@/lib/api/types'
import { useNow } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { cardEta, headStartedAt, inTurn, lineCards, minutes, stepText } from './mergeLine'

/** Scrolls to a card and focuses it (its open button when it has one). */
export function goToCard(number: number): void {
  const el = document.querySelector<HTMLElement>(`[data-card-number="${number}"]`)
  if (!el) return
  el.scrollIntoView({ behavior: window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'center', inline: 'center' })
  const target = el.querySelector<HTMLElement>('button, a') ?? el
  target.focus({ preventScroll: true })
}

const SHORT: Record<string, string> = {
  rebase: 'rebasing', resolve: 'resolving a conflict', tests: 'in tests', fix: 'fixing tests', push: 'pushing', ci: 'in CI',
  merging: 'merging', deploy: 'deploying', verify: 'verifying', paused: 'paused',
}

function shortStep(card: BoardCard, now: number): string {
  if (!inTurn(card)) return card.merge_step === 'stepped_aside' ? 'stepped aside' : 'queued'
  const m = minutes(card.merge_step_started_at, now)
  const label = SHORT[card.merge_step ?? ''] ?? 'in progress'
  return `${label}${m != null ? ` ${m}m` : ''}`
}

/** "Merge queue" above the board: the line in order, the current step of #1, the ETA. One line on mobile. */
export function MergeQueueStrip({ cards, turnSeconds, mobile, ciMerge = false }: { cards: BoardCard[]; turnSeconds?: number[]; mobile: boolean; ciMerge?: boolean }) {
  const now = useNow(true, 30_000)
  const [open, setOpen] = useState(false)
  const line = lineCards(cards)
  const head0 = headStartedAt(line)
  if (line.length === 0) return null
  const head = line[0]
  const lastEta = cardEta(line[line.length - 1], turnSeconds, now, head0)
  const summary = `Merge queue: ${line.length} · #${head.number} ${shortStep(head, now)}`
  const list = (
    <ol data-testid="merge-queue-list" className="flex min-w-0 flex-col gap-1 sm:max-h-20 sm:flex-row sm:flex-wrap sm:items-center sm:gap-x-3 sm:overflow-y-auto">
      {line.map((c) => {
        const eta = cardEta(c, turnSeconds, now, head0)
        return (
          <li key={c.number} className="min-w-0">
            <button
              type="button"
              data-testid={`merge-queue-item-${c.number}`}
              onClick={() => goToCard(c.number)}
              className="flex max-w-full items-center gap-1.5 rounded-md px-1.5 py-1 text-left text-xs hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring"
            >
              <span className="font-mono font-medium text-muted-foreground">{c.merge_line_pos}.</span>
              <span className="font-mono font-medium">#{c.number}</span>
              <Hint focusable={false} text={c.title} className="min-w-0"><span className="block max-w-[16rem] truncate text-muted-foreground max-md:max-w-[12rem]">{c.title}</span></Hint>
              {inTurn(c) && <span data-testid="merge-queue-step" aria-live="polite" className="shrink-0 text-brand tabular-nums">{stepText(c, turnSeconds, now, ciMerge)}</span>}
              {c.merge_line_pos !== 1 && eta && <span className="shrink-0 text-muted-foreground tabular-nums">{eta}</span>}
            </button>
          </li>
        )
      })}
    </ol>
  )
  return (
    <section data-testid="merge-queue-strip" aria-label="Merge queue" className="mx-3 mb-2 rounded-lg border bg-card px-2 py-1.5 max-md:mx-2">
      {mobile ? (
        <>
          <button
            type="button"
            data-testid="merge-queue-toggle"
            aria-expanded={open}
            onClick={() => setOpen((o) => !o)}
            className="flex min-h-11 w-full items-center gap-2 text-left text-xs font-medium"
          >
            <GitMergeIcon className="size-3.5 shrink-0 text-brand" aria-hidden />
            <span className="min-w-0 flex-1 truncate" data-testid="merge-queue-summary" aria-live="polite">{summary}</span>
            <ChevronDownIcon className={cn('size-4 shrink-0 transition-transform', open && 'rotate-180')} aria-hidden />
          </button>
          {open && <div className="pb-1">{list}</div>}
        </>
      ) : (
        <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
          <span className="flex items-center gap-1.5 text-xs font-semibold"><GitMergeIcon className="size-3.5 text-brand" aria-hidden /> Merge queue</span>
          {list}
          {lastEta && <span data-testid="merge-queue-eta" className="ml-auto text-xs text-muted-foreground tabular-nums">all merged {lastEta}</span>}
        </div>
      )}
    </section>
  )
}
