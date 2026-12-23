import { useState } from 'react'
import { BookOpenIcon, ChevronDownIcon, CheckIcon, FileTextIcon, LightbulbIcon, PlayIcon, TicketIcon, XIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { HttpError } from '@/lib/api/client'
import type { SurpriseBoard, SurpriseCard as Card, SurpriseEvidence, SurpriseTaken } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from 'cn'
import { useRejectCard, useTakeCard } from './hooks'
import '../ideas.css'
import { evidenceHref, resultText, RISK_CHIP, runLabel, SIZE_LABEL } from './lib'

export type Done =
  | { kind: 'idea'; id: number }
  | { kind: 'run'; id: number; taken: SurpriseTaken }
  | { kind: 'closed'; id: number }
  | { kind: 'used' }

const SIZE_COLOR: Record<Card['size'], string> = { small: 'yellow', medium: 'orange', bold: 'violet' }

const KIND_ICON: Record<string, typeof TicketIcon> = { ticket: TicketIcon, note: BookOpenIcon, idea: LightbulbIcon, run: PlayIcon, file: FileTextIcon, doc: FileTextIcon }

function Evidence({ items, repo, slug }: { items: SurpriseEvidence[]; repo: string; slug: string | null }) {
  const [open, setOpen] = useState(false)
  return (
    <div data-testid="card-evidence">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className="flex min-h-11 w-full items-center justify-between gap-2 rounded-md text-left text-xs font-medium text-foreground/80 hover:text-foreground md:min-h-8"
      >
        <span>Evidence · {items.length}</span>
        <ChevronDownIcon className={cn('size-4 transition-transform', open && 'rotate-180')} aria-hidden />
      </button>
      {open && (
        <ul className="mt-1 space-y-1">
          {items.map((e) => {
            const Icon = KIND_ICON[e.kind] ?? FileTextIcon
            const href = evidenceHref(e, repo, slug)
            const label = e.label || e.ref
            return (
              <li key={`${e.kind}:${e.ref}`} className="flex items-start gap-2 text-xs">
                <Icon className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" aria-hidden />
                {href
                  ? <a href={href} target="_blank" rel="noreferrer noopener" className="min-w-0 break-words underline underline-offset-2 hover:text-foreground">{label}</a>
                  : <span className="min-w-0 break-words">{label}</span>}
                <span className="sr-only">({e.kind})</span>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

const VERDICT: Record<string, string> = {
  Good: 'text-emerald-800 dark:text-emerald-300', Bad: 'text-amber-900 dark:text-amber-300', Ugly: 'text-red-800 dark:text-red-300',
}

function Critic({ card }: { card: Card }) {
  const rows: [string, string[]][] = [['Good', card.good], ['Bad', card.bad], ['Ugly', card.ugly]]
  return (
    <div data-testid="card-critic" className="rounded-lg bg-background/60 p-3 text-xs">
      <p className="font-medium">Critic · risk {card.risk}</p>
      <p className="mt-0.5 text-foreground/80">{card.risk_reason}</p>
      <dl className="mt-2 space-y-1.5">
        {rows.map(([name, lines]) => (
          <div key={name} className="grid grid-cols-[3rem_1fr] gap-2">
            <dt className={cn('font-semibold', VERDICT[name])}>{name}</dt>
            <dd className="min-w-0 space-y-0.5 break-words">{lines.map((l) => <p key={l}>{l}</p>)}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

/** One Surprise me card: the proposal, the critic's verdict, its evidence, and what to do with it (Idea, Idea + run, Not this). */
export function SurpriseCard({ card, repo, slug, boards, done, onDone }: { card: Card; repo: string; slug: string | null; boards: readonly SurpriseBoard[] | undefined; done?: Done | null; onDone?: (d: Done) => void }) {
  const take = useTakeCard()
  const reject = useRejectCard()
  const [localDone, setLocalDone] = useState<Done | null>(null)
  const setDone = (d: Done) => { setLocalDone(d); onDone?.(d) }
  const shownDone = done ?? localDone
  const [rejecting, setRejecting] = useState(false)
  const [reason, setReason] = useState('')
  const [error, setError] = useState<{ text: string; ideaId?: number } | null>(null)
  const busy = take.isPending || reject.isPending

  const keep = (run: boolean, ideaId?: number) => {
    setError(null)
    take.mutate({ card: card.id, run, ideaId }, {
      onSuccess: (t) => setDone(run ? { kind: 'run', id: t.idea.id, taken: t } : { kind: 'idea', id: t.idea.id }),
      onError: (e) => {
        if (e instanceof HttpError && e.status === 409) { setDone({ kind: 'used' }); return }
        const body = e instanceof HttpError ? (e.body as { idea_id?: number } | undefined) : undefined
        setError({ text: e.message, ideaId: body?.idea_id ?? ideaId })
      },
    })
  }
  const notThis = () => {
    setError(null)
    reject.mutate({ card: card.id, reason: reason.trim() }, {
      onSuccess: (r) => setDone({ kind: 'closed', id: r.idea.id }),
      onError: (e) => {
        if (e instanceof HttpError && e.status === 409) { setDone({ kind: 'used' }); return }
        setError({ text: e.message })
      },
    })
  }

  return (
    <article data-testid="surprise-card" data-size={card.size} data-color={SIZE_COLOR[card.size]} className="paper flex min-w-0 flex-col gap-3 rounded-xl border border-[color-mix(in_srgb,var(--hue)_45%,var(--border))] p-4">
      <div className="flex items-center justify-between gap-2">
        <span className={cn('rounded-full bg-background/70 px-2.5 py-0.5 text-xs font-semibold')}>{SIZE_LABEL[card.size]}</span>
        <span className={cn('rounded-full px-2.5 py-0.5 text-xs font-medium', RISK_CHIP[card.risk])}>Risk {card.risk}</span>
      </div>
      <h3 className="text-base leading-snug font-semibold">{card.title}</h3>
      <p className="text-sm"><strong className="font-semibold">Problem. </strong>{card.problem}</p>
      <p className="text-sm"><strong className="font-semibold">Shape. </strong>{card.shape}</p>
      <Critic card={card} />
      <Evidence items={card.evidence} repo={repo} slug={slug} />
      <div className="mt-auto flex flex-col gap-2 border-t border-dashed pt-3">
        {shownDone ? (
          <div data-testid="card-result" role="status" className="flex items-start gap-2 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-900 dark:bg-emerald-400/10 dark:text-emerald-200">
            <CheckIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
            <div className="min-w-0">
              {shownDone.kind === 'idea' && <p>Saved as <Link to={repoPath(repo, `/ideas/${shownDone.id}`)} className="font-semibold underline">idea #{shownDone.id}</Link> · Spark</p>}
              {shownDone.kind === 'run' && (
                <>
                  <p className="font-semibold">{resultText(shownDone.taken.state, shownDone.taken.ticket?.number ?? 0)}</p>
                  <p>Idea <Link to={repoPath(repo, `/ideas/${shownDone.id}`)} className="underline">#{shownDone.id}</Link>{shownDone.taken.warning ? ` · ${shownDone.taken.warning}` : ''}</p>
                </>
              )}
              {shownDone.kind === 'used' && <p>You already used this card.</p>}
              {shownDone.kind === 'closed' && <p>Closed as <Link to={repoPath(repo, `/ideas/${shownDone.id}`)} className="font-semibold underline">idea #{shownDone.id}</Link>. It will not be proposed again.</p>}
            </div>
          </div>
        ) : rejecting ? (
          <div className="flex flex-col gap-2">
            <label htmlFor={`reason-${card.id}`} className="text-xs font-medium">Why not? (optional)</label>
            <Textarea id={`reason-${card.id}`} value={reason} onChange={(e) => setReason(e.target.value)} rows={2} maxLength={500} placeholder="we already tried this" />
            <div className="flex gap-2">
              <Button variant="outline" className="max-md:h-11 max-md:flex-1" disabled={busy} onClick={() => setRejecting(false)}>Cancel</Button>
              <Button className="max-md:h-11 max-md:flex-1" disabled={busy} onClick={notThis}>Save as closed</Button>
            </div>
          </div>
        ) : (
          <>
            <div className="flex flex-col gap-2">
              <Button variant="outline" className="max-md:h-11" disabled={busy} onClick={() => keep(false)}>Idea</Button>
              <Button className="h-auto min-h-8 whitespace-normal max-md:min-h-11" disabled={busy} onClick={() => keep(true)}>{runLabel(card, boards)}</Button>
            </div>
            <Button variant="ghost" className="max-md:h-11" disabled={busy} onClick={() => setRejecting(true)}><XIcon aria-hidden /> Not this</Button>
          </>
        )}
        {error && (
          <div role="alert" data-testid="card-error" className="flex flex-col gap-2 text-sm text-destructive">
            <p className="break-words">{error.text}</p>
            {error.ideaId !== undefined && !rejecting && (
              <>
                <p>Saved as <Link to={repoPath(repo, `/ideas/${error.ideaId}`)} className="font-semibold underline">idea #{error.ideaId}</Link>, no ticket yet.</p>
                <Button variant="outline" className="max-md:h-11" disabled={busy} onClick={() => keep(true, error.ideaId)}>Try again · Idea + run</Button>
              </>
            )}
          </div>
        )}
      </div>
    </article>
  )
}
