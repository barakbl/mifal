import { useState } from 'react'
import { LoaderCircleIcon, MessageCircleQuestionIcon, TriangleAlertIcon, XIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { NoteMarkdown } from '@/features/knowledge/map/NoteMarkdown'
import type { IdeaAskRes } from '@/lib/api/types'
import { repoPath, useOptionalRepoId } from '@/lib/repo'
import { approx, DEFAULT_ESTIMATES, usd } from './format'
import { useEstimates } from './hooks'
import { noteColor } from '../lib'
import '../ideas.css'

/** The Ask box of the Ideas page. A question is sent when the person presses Ask, and its cost is on the button. */
export function AskBox({ busy, onAsk }: { busy: boolean; onAsk: (question: string) => void }) {
  const estimates = useEstimates().data ?? DEFAULT_ESTIMATES
  const [q, setQ] = useState('')
  return (
    <form
      data-testid="ask-box"
      role="search"
      aria-label="Ask your ideas"
      className="flex min-w-0 flex-1 basis-64 gap-2 max-md:basis-full"
      onSubmit={(e) => { e.preventDefault(); if (q.trim() && !busy) onAsk(q.trim()) }}
    >
      <div className="relative min-w-0 flex-1">
        <MessageCircleQuestionIcon className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
        <Input value={q} onChange={(e) => setQ(e.target.value)} maxLength={1000} placeholder="Ask across your ideas" aria-label="Ask a question about your ideas" className="h-11 pl-9 md:h-9" />
      </div>
      <Button type="submit" variant="outline" className="h-11 shrink-0 md:h-9" disabled={!q.trim() || busy}>Ask · {approx(estimates.ask)}</Button>
    </form>
  )
}

interface AnswerProps {
  question: string
  pending: boolean
  error: Error | null
  data: IdeaAskRes | undefined
  onRetry: () => void
  onDismiss: () => void
}

/** The answer above the board: the text, a chip that opens each idea it is about, its cost and Dismiss. */
export function AskAnswer({ question, pending, error, data, onRetry, onDismiss }: AnswerProps) {
  const repo = useOptionalRepoId() ?? ''
  const frame = 'rounded-xl border bg-card p-4 text-sm'
  if (pending) {
    return (
      <div role="status" aria-live="polite" data-testid="ask-answering" className={`${frame} flex items-center gap-3`}>
        <LoaderCircleIcon className="size-4 shrink-0 animate-spin" aria-hidden />
        <p className="min-w-0 break-words">Looking through your ideas for “{question}”…</p>
      </div>
    )
  }
  if (error) {
    return (
      <div role="alert" data-testid="ask-failed" className={`${frame} flex flex-wrap items-start gap-3 border-red-300 bg-red-50 dark:border-red-800/60 dark:bg-red-950/30`}>
        <TriangleAlertIcon className="mt-0.5 size-4 shrink-0 text-red-600" aria-hidden />
        <p className="min-w-48 flex-1 break-words">{error.message}</p>
        <span className="flex gap-2">
          <Button type="button" variant="outline" className="h-11 md:h-9" onClick={onRetry}>Retry</Button>
          <Button type="button" variant="ghost" className="h-11 md:h-9" onClick={onDismiss}>Dismiss</Button>
        </span>
      </div>
    )
  }
  if (!data) return null
  return (
    <section data-testid="ask-answer" aria-label="Answer" className={`${frame} flex flex-col gap-3`}>
      <div className="flex items-start gap-2">
        <p className="min-w-0 flex-1 text-xs break-words text-muted-foreground">You asked: {question}</p>
        <Button type="button" variant="ghost" className="-mt-2 -mr-2 size-11 shrink-0 md:size-9" aria-label="Dismiss the answer" onClick={onDismiss}><XIcon aria-hidden /></Button>
      </div>
      <NoteMarkdown text={data.answer} onLink={() => undefined} className="break-words" />
      {data.ideas.length > 0 && (
        <ul aria-label="Ideas in the answer" className="flex flex-wrap gap-2">
          {data.ideas.map((i) => (
            <li key={i.id}>
              <Link to={repoPath(repo, `/ideas/${i.id}`)} data-color={noteColor(i.tags ?? [])} className="mini-note inline-flex min-h-11 max-w-full items-center rounded-[2px_2px_10px_2px] px-3 text-sm shadow-xs hover:-translate-y-px md:min-h-8"><span className="truncate">{i.title}</span></Link>
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs text-muted-foreground tabular-nums">This answer cost {usd(data.cost_usd)}</p>
    </section>
  )
}
