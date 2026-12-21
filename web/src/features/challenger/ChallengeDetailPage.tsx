import { ArrowLeftIcon, TriangleAlertIcon } from 'lucide-react'
import { Link, useParams } from 'react-router'
import { toast } from 'sonner'
import { SiteHeader } from '@/components/site-header'
import { Badge } from '@/components/ui/badge'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import { HttpError } from '@/lib/api/client'
import { repoPath, useRepoId } from '@/lib/repo'
import { Banner, CapBanner } from './Banners'
import { ActionsBar } from './detail/ActionsBar'
import { FactCheckPanel } from './detail/FactCheckPanel'
import { FollowThrough } from './detail/FollowThrough'
import { RequestsPanel } from './detail/RequestsPanel'
import { ProposalPanel } from './detail/ProposalPanel'
import { useAcceptChallenge, useAnswerFactCheck, useAnswerRequest, useChallenge, useChallengeBudget, useCreateTicketFromDraft, useDismissChallenge, useFactCheck, useLook, useRetrySecondLook, useRunFactCheck, useUndoChallenge } from './hooks'
import { cardRef, costLabel, dayLabel, draftOf, EVIDENCE_LABEL, factCheckId, STATE_LABEL, TARGET_LABEL, wasUndone } from './lib'

const H = 'text-xs font-semibold tracking-wide text-muted-foreground uppercase'
const msg = (e: unknown) => (e instanceof Error ? e.message : String(e))

/** One challenge on its own page: the evidence, the fact check, the proposal, and what the owner may do with it. */
export default function ChallengeDetailPage() {
  const repo = useRepoId()
  const id = Number(useParams().id)
  const q = useChallenge(repo, id)
  const c = q.data
  usePageTitle([c ? cardRef(c.id) : 'Challenge', 'Challenger'])
  const checkId = c ? factCheckId(c.linked_fact_checks) : null
  const check = useFactCheck(repo, checkId)
  const runCheck = useRunFactCheck(repo, checkId ?? 0)
  const answerCheck = useAnswerFactCheck(repo, checkId ?? 0)
  const accept = useAcceptChallenge(repo)
  const dismiss = useDismissChallenge(repo)
  const ticket = useCreateTicketFromDraft(repo)
  const look = useLook(repo)
  const answer = useAnswerRequest(repo)
  const retry = useRetrySecondLook(repo)
  const undo = useUndoChallenge(repo)
  const budget = useChallengeBudget(repo, c != null)

  const back = (
    <Link to={repoPath(repo, '/challenger')} className="inline-flex min-h-11 items-center gap-1 text-sm text-muted-foreground hover:text-foreground sm:min-h-0" data-testid="back">
      <ArrowLeftIcon className="size-4" aria-hidden /> Challenger
    </Link>
  )
  if (!Number.isFinite(id) || q.isError) {
    return (
      <Shell back={back}>
        <LoadError title="Couldn’t load the challenge" error={(q.error as Error | null) ?? new Error('error: not a challenge. next: open one from the board')} onRetry={() => void q.refetch()} retrying={q.isFetching} />
      </Shell>
    )
  }
  if (!c) return <Shell back={back}><Skeleton className="h-64 w-full rounded-xl" aria-label="Loading challenge" data-testid="challenge-loading" /></Shell>

  const undone = wasUndone(c)
  const draft = c.proposal_kind === 'ticket_draft' ? draftOf(c) : null
  const create = () => { if (draft) ticket.mutate({ id: c.id, ...draft }) }
  const onAccept = () => (draft ? create() : accept.mutate(c.id))
  const doLook = () =>
    look.mutate({ challenge_id: c.id }, {
      onSuccess: (r) => {
        if (r.outcome === 'failed' || r.outcome === 'dropped') toast.error('The look found nothing to change', { description: r.reason || undefined })
        else if (r.outcome === 'note') toast('The look wrote a note, no change to this card')
        else toast.success('The look was added to the card')
      },
    })
  const undoRefused = undo.error instanceof HttpError && undo.error.status === 409
  const lookError = look.isError ? msg(look.error) : null
  const checkApproved = (check.data?.approval ?? 'approved') === 'approved'
  const running = (c.state === 'testing' && Boolean(checkId) && checkApproved) || runCheck.isPending || answerCheck.isPending
  const evidence = c.evidence
  const checkNow = check.data ?? null
  const fcChip = checkNow?.last_result ?? (running ? 'running' : null)

  return (
    <Shell back={back}>
      <header className="mb-6 grid gap-2" data-testid="detail-header">
        <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          <Badge variant={c.target === 'owner' ? 'default' : 'secondary'}>{c.target === 'owner' ? 'About you' : TARGET_LABEL[c.target]}</Badge>
          <span className="font-mono text-xs">{cardRef(c.id)}</span>
          <span data-testid="detail-state">{STATE_LABEL[c.state]}</span>
        </div>
        <h1 className="text-2xl font-semibold tracking-tight text-balance" data-testid="detail-title">{c.title}</h1>
        <div className="flex flex-wrap gap-1.5 text-xs">
          {fcChip && <Badge variant="outline" data-testid="chip-fact-check">Fact check · {fcChip}</Badge>}
          <Badge variant="outline" data-testid="chip-evidence">{EVIDENCE_LABEL[c.evidence_level] ?? `Level ${c.evidence_level}`} · n={c.cases.length || evidence.length}</Badge>
          <Badge variant="outline" className="border-dashed" data-testid="chip-cost">≈ {costLabel(c)} est.</Badge>
          <Badge variant="outline">Opened {dayLabel(c.created_at)}</Badge>
        </div>
      </header>

      <div className="grid gap-6 pb-40 lg:grid-cols-[11fr_9fr] lg:pb-0" data-testid="detail-grid">
        <div className="grid min-w-0 content-start gap-5">
          <section aria-labelledby="ev-h" className="grid gap-2" data-testid="evidence">
            <h2 id="ev-h" className={H}>Evidence</h2>
            {evidence.length === 0 ? <p className="text-sm text-muted-foreground">No evidence was recorded.</p> : (
              <ul className="grid list-disc gap-1 pl-5 text-sm">
                {evidence.map((e, i) => <li key={`${e.type}:${e.ref}:${i}`}>{e.fact || `${e.type} ${e.ref}`}</li>)}
              </ul>
            )}
            <div className="flex flex-wrap gap-1.5">
              {evidence.map((e, i) => <EvidenceLink key={`${e.type}:${e.ref}:${i}`} type={e.type} id={e.ref} repo={repo} />)}
            </div>
          </section>
          <FactCheckPanel
            check={checkNow} running={running} linkedText={checkId == null ? c.linked_fact_checks[0] : undefined}
            runError={runCheck.isError ? msg(runCheck.error) : answerCheck.isError ? msg(answerCheck.error) : null} onRun={() => runCheck.mutate()}
            onAnswer={(allow) => answerCheck.mutate(allow)} answering={answerCheck.isPending}
          />
          {c.ugly && (
            <section aria-labelledby="ug-h" className="grid gap-2" data-testid="ugly">
              <h2 id="ug-h" className={H}>The ugly line</h2>
              <blockquote className="border-l-2 pl-3 font-mono text-xs text-muted-foreground">{c.ugly}</blockquote>
            </section>
          )}
        </div>

        <div className={`grid min-w-0 content-start gap-5${(c.requests ?? []).some((q) => q.state === 'open') ? ' max-lg:order-first' : ''}`} aria-live="polite">
          {budget.data && <CapBanner budget={budget.data} settingsTo="/settings#challenger" />}
          {undoRefused && (
            <Banner tone="warn" icon={<TriangleAlertIcon />} testId="undo-refused-banner">
              <strong>Undo is no longer possible.</strong> {msg(undo.error)}
              <span className="mt-1 block text-xs text-muted-foreground">Nothing was changed. Edit the note by hand if you want it back.</span>
            </Banner>
          )}
          {undo.isError && !undoRefused && <p role="alert" className="text-sm text-destructive" data-testid="undo-error">{msg(undo.error)}</p>}
          {accept.isError && <p role="alert" className="text-sm text-destructive" data-testid="accept-error">{msg(accept.error)}</p>}
          {lookError && !(look.error instanceof HttpError && look.error.status === 429) && <p role="alert" className="text-sm text-destructive" data-testid="look-error">{lookError}</p>}
          {(c.requests?.length ?? 0) > 0 && (
            <RequestsPanel
              requests={c.requests ?? []} busy={answer.isPending || retry.isPending} error={answer.isError ? msg(answer.error) : retry.isError ? msg(retry.error) : null}
              canRetry={c.second_look_pending === true} retrying={retry.isPending} onRetry={() => retry.mutate(c.id)}
              answering={answer.isPending ? answer.variables?.requestId ?? null : null}
              onAnswer={(requestId, a) => answer.mutate({ id: c.id, requestId, answer: a })}
            />
          )}
          {undone ? (
            <div className="grid gap-1 rounded-xl border bg-muted/40 p-4 text-sm" data-testid="undone">
              <p className="font-semibold">Undone</p>
              <p className="text-muted-foreground">The change was taken back{c.effect?.undone_at ? ` on ${dayLabel(c.effect.undone_at)}` : ''}. The card stays as a record.</p>
              <Link to={repoPath(repo, '/challenger')} className="min-h-11 text-brand underline-offset-2 hover:underline sm:min-h-0">Back to the board</Link>
            </div>
          ) : (
            <>
              <ProposalPanel c={c} repo={repo} creating={ticket.isPending} ticketError={ticket.isError ? msg(ticket.error) : null} onRetry={create} />
              <ActionsBar
                c={c} busy={accept.isPending || dismiss.isPending || ticket.isPending || look.isPending}
                dismissError={dismiss.isError ? msg(dismiss.error) : null} undoing={undo.isPending}
                onAccept={onAccept} onLook={doLook} onUndo={() => undo.mutate(c.id)}
                onDismiss={(reason) => dismiss.mutate({ id: c.id, reason })}
              />
            </>
          )}
          {c.state === 'applied' && !undone && <FollowThrough c={c} repo={repo} />}
          {c.state === 'closed' && (
            <p className="text-sm text-muted-foreground" data-testid="closed-note">
              Closed{c.outcome ? ` as ${c.outcome.replace('_', ' ')}` : ''} on {dayLabel(c.updated_at)}.
              {c.events.filter((e) => e.kind === 'dismissed' || e.to_state === 'closed').slice(-1).map((e) => e.why && <span key={e.id}> “{e.why}”</span>)}
            </p>
          )}
        </div>
      </div>
    </Shell>
  )
}

function Shell({ back, children }: { back: React.ReactNode; children: React.ReactNode }) {
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-[96rem] px-4 py-6 sm:px-6 sm:py-8">
        <div className="mb-3">{back}</div>
        {children}
      </main>
    </div>
  )
}

/** A link chip to what the evidence points at: a run, a note, a finding. */
function EvidenceLink({ type, id, repo }: { type: string; id: string; repo: string }) {
  const chip = 'inline-flex min-h-8 items-center rounded-full border px-2.5 text-xs text-brand hover:bg-muted max-md:min-h-11'
  if (type === 'run' || type === 'step') {
    const [ticket, seq] = id.split('/')
    return ticket && seq ? <Link to={repoPath(repo, `/runs/${ticket}/${seq}`)} className={chip}>Run {ticket}/{seq}</Link> : null
  }
  if (type === 'note') return <Link to={`${repoPath(repo, '/knowledge')}?note=${encodeURIComponent(id)}`} className={chip}>Note {id.split('/').pop()}</Link>
  return null
}
