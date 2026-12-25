import { AlignLeftIcon, BarChart3Icon, BrainIcon, TriangleAlertIcon, Undo2Icon, XIcon, type LucideIcon } from 'lucide-react'
import { useCallback, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetTitle } from '@/components/ui/sheet'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { HttpError } from '@/lib/api/client'
import type { ChallengeDetail } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { Banner, CapBanner } from './Banners'
import { ActionsBar } from './detail/ActionsBar'
import { FactCheckPanel } from './detail/FactCheckPanel'
import { FollowThrough } from './detail/FollowThrough'
import { ProposalPanel } from './detail/ProposalPanel'
import { RequestsPanel } from './detail/RequestsPanel'
import { useAcceptChallenge, useAnswerFactCheck, useAnswerRequest, useChallenge, useChallengeBudget, useCreateTicketFromDraft, useDismissChallenge, useFactCheck, useLook, useRetrySecondLook, useRunFactCheck, useUndoChallenge } from './hooks'
import { CostChip, EvidenceChip } from './ChallengeChips'
import { setCardLookError, useCardLookErrors } from './lookStore'
import { cardRef, dayLabel, dayTimeLabel, draftFits, draftOf, factCheckId, STATE_LABEL, wasUndone } from './lib'
import { TargetTag } from './TargetTag'

const H = 'flex items-center gap-1.5 text-xs font-semibold tracking-wide text-muted-foreground uppercase [&_svg]:size-3.5'
const msg = (e: unknown) => (e instanceof Error ? e.message : String(e))

/** What the board sends with a card link, so closing the drawer goes back one step instead of pushing the board again. */
export interface FromBoard { fromBoard?: boolean }

/** In short, What you get, The risk (#1281): the first thing in the drawer, in plain words. */
function PlainTexts({ c }: { c: Pick<ChallengeDetail, 'plain' | 'cost_estimate'> }) {
  // #1288: a look card without its own What you get shows no such row; its trade is a cost, shown under What it costs
  const rows = ([['In short', c.plain.summary, 'plain-summary'], ['What you get', c.plain.gain, 'plain-gain'], ['The risk', c.plain.risk, 'plain-risk']] as [string, string, string][]).filter(([, text]) => text)
  // #1289: right under The risk. An open card shows the estimate; an applied or closed one shows what was estimated and what it cost.
  const cost = c.cost_estimate?.text || c.cost_estimate?.summary
  if (cost) rows.push(['Cost estimate', cost, 'plain-cost'])
  return (
    <dl className="grid gap-3 rounded-xl border bg-muted/30 p-3.5" data-testid="plain-texts">
      {rows.map(([label, text, id]) => (
        <div key={id} className="grid gap-0.5">
          <dt className={H}>{label}</dt>
          <dd className="min-w-0 text-sm leading-snug break-words" data-testid={id}>{text}</dd>
        </div>
      ))}
    </dl>
  )
}

/**
 * One challenge in a drawer over the board (design #1197, option A): a sheet on the right, full screen on a phone. The header and
 * the actions stay in place and the middle scrolls. The address stays `/r/:repo/challenger/:id`, so a direct link, a reload and a link
 * from the Inbox open the board with this drawer; closing it (the X, Esc, the overlay, Back) leads back to the board with its filter.
 */
export function ChallengeDrawer({ id }: { id: number }) {
  const repo = useRepoId()
  const navigate = useNavigate()
  const location = useLocation()
  const fromBoard = (location.state as FromBoard | null)?.fromBoard === true
  const close = useCallback(() => {
    if (fromBoard) navigate(-1)
    else navigate({ pathname: repoPath(repo, '/challenger'), search: location.search }, { replace: true })
  }, [fromBoard, navigate, repo, location.search])
  const q = useChallenge(repo, id)
  const c = q.data

  return (
    <Sheet open onOpenChange={(open) => { if (!open) close() }}>
      <SheetContent
        side="right" showCloseButton={false}
        overlayClassName="bg-black/40 supports-backdrop-filter:backdrop-blur-none"
        className="gap-0 p-0 outline-none data-[side=right]:w-full data-[side=right]:sm:max-w-[520px]"
        data-testid="challenge-drawer"
        finalFocus={() => document.querySelector<HTMLElement>(`[data-testid="challenge-${id}"] a`) ?? true}
      >
        {c ? <Content c={c} repo={repo} /> : (
          <>
            <div className="flex shrink-0 items-center justify-between gap-2 border-b px-4 py-3">
              <SheetTitle className="text-base font-semibold">{Number.isFinite(id) ? `Challenge ${cardRef(id)}` : 'Challenge'}</SheetTitle>
              <CloseButton />
            </div>
            <SheetDescription className="sr-only">One challenge of the Challenger</SheetDescription>
            <div className="min-h-0 flex-1 overflow-y-auto p-4">
              {!Number.isFinite(id) || q.isError ? (
                <LoadError title="Couldn’t load the challenge" error={(q.error as Error | null) ?? new Error('error: not a challenge. next: open one from the board')} onRetry={() => void q.refetch()} retrying={q.isFetching} />
              ) : (
                <Skeleton className="h-64 w-full rounded-xl" aria-label="Loading challenge" data-testid="challenge-loading" />
              )}
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  )
}

function CloseButton() {
  return (
    <SheetClose render={<Button type="button" variant="ghost" size="icon" className="shrink-0 max-md:size-11" data-testid="drawer-close" />}>
      <XIcon aria-hidden />
      <span className="sr-only">Close</span>
    </SheetClose>
  )
}

function Content({ c, repo }: { c: ChallengeDetail; repo: string }) {
  const id = c.id
  const checkId = factCheckId(c.linked_fact_checks)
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
  const budget = useChallengeBudget(repo, true)

  const undone = wasUndone(c)
  const [opened, setOpened] = useState(false)
  const draft = c.proposal_kind === 'ticket_draft' ? draftOf(c) : null
  const draftRead = draft != null && (opened || draftFits(draft))
  const create = () => { if (draft) ticket.mutate({ id, ...draft }) }
  const onAccept = () => (draft ? create() : accept.mutate(id))
  const doLook = () =>
    look.mutate({ challenge_id: id }, {
      onError: (e) => { if (!(e instanceof HttpError && e.status === 429)) setCardLookError(c.id, msg(e)) },
      onSuccess: (r) => {
        setCardLookError(c.id, null)
        if (r.outcome === 'failed' || r.outcome === 'dropped') toast.error('The look found nothing to change', { description: r.reason || undefined })
        else if (r.outcome === 'note') toast('The look wrote a note, no change to this card')
        else toast.success('The look was added to the card')
      },
    })
  const undoRefused = undo.error instanceof HttpError && undo.error.status === 409
  const storedLookError = useCardLookErrors()[c.id] ?? null // the card keeps a failed look after the drawer is closed (#1312 D24)
  const lookError = look.isError ? msg(look.error) : storedLookError
  const checkApproved = (check.data?.approval ?? 'approved') === 'approved'
  const running = (c.state === 'testing' && Boolean(checkId) && checkApproved) || runCheck.isPending || answerCheck.isPending
  const evidence = c.evidence
  const checkNow = check.data ?? null
  const fcChip = checkNow?.last_result ?? (running ? 'running' : null)
  const refusal = [accept.error, ticket.error].find((e) => e instanceof HttpError && (e.body as { reason?: string } | undefined)?.reason === 'claim_gone')
  const claimGone = refusal ? msg(refusal) : null // #1447: the card was checked again and closed itself: nothing was created
  const messages = (
    <div className="grid gap-3 empty:hidden" aria-live="polite">
      {claimGone && (
        <Banner tone="warn" icon={<TriangleAlertIcon />} testId="claim-gone">
          <strong>Nothing was created.</strong> {claimGone}
        </Banner>
      )}
      {budget.data && <CapBanner budget={budget.data} settingsTo="/settings#challenger" />}
      {undoRefused && (
        <Banner tone="warn" icon={<TriangleAlertIcon />} testId="undo-refused-banner">
          <strong>Undo is no longer possible.</strong> {msg(undo.error)}
          <span className="mt-1 block text-xs text-muted-foreground">Nothing was changed. Edit the note by hand if you want it back.</span>
        </Banner>
      )}
      {undo.isError && !undoRefused && <p role="alert" className="text-sm text-destructive" data-testid="undo-error">{msg(undo.error)}</p>}
      {accept.isError && !claimGone && <p role="alert" className="text-sm text-destructive" data-testid="accept-error">{msg(accept.error)}</p>}
    </div>
  )

  const shownFacts = evidence.slice(0, FACTS_SHOWN)
  const links = evidence.map((e) => linkOf(e.type, e.ref, repo)).filter((l): l is EvLink => l !== null)
  const moreLinks = Math.max(0, links.length - LINKS_SHOWN)

  return (
    <>
      <header className="grid shrink-0 gap-2 border-b px-4 py-3" data-testid="detail-header">
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <TargetTag target={c.target} />
          <span className="font-mono text-xs">{cardRef(c.id)}</span>
          <span aria-hidden>·</span>
          <span data-testid="detail-state">{undone ? 'Undone' : STATE_LABEL[c.state]}</span>
          <span className="ml-auto"><CloseButton /></span>
        </div>
        <SheetTitle className="text-lg leading-snug font-semibold text-balance" data-testid="detail-title">{c.title}</SheetTitle>
        <SheetDescription className="sr-only">One challenge of the Challenger: what was found, what you get, the risk and what you can do</SheetDescription>
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          <EvidenceChip level={c.evidence_level} count={c.cases.length || evidence.length} factCheck={c.fact_check ?? (fcChip ? { result: fcChip } : null)} />
          <CostChip amount={c.cost_amount} unit={c.cost_unit} />
          <span className="text-muted-foreground" data-testid="detail-opened">Opened {dayLabel(c.created_at)}</span>
        </div>
      </header>

      <div className="grid min-h-0 flex-1 content-start gap-5 overflow-y-auto overflow-x-hidden px-4 py-4" data-testid="drawer-body">
        {undone && (
          <Banner tone="warn" icon={<Undo2Icon />} testId="undone">
            <strong>Undone {c.effect?.undone_at ? dayTimeLabel(c.effect.undone_at) : dayLabel(c.updated_at)}.</strong>{' '}
            The change was taken back. The card stays here as a record.
          </Banner>
        )}
        {messages}
        <PlainTexts c={c} />
        {(c.requests?.length ?? 0) > 0 && (
          <RequestsPanel
            requests={c.requests ?? []} busy={answer.isPending || retry.isPending} error={answer.isError ? msg(answer.error) : retry.isError ? msg(retry.error) : null}
            canRetry={c.second_look_pending === true} retrying={retry.isPending} onRetry={() => retry.mutate(c.id)}
            answering={answer.isPending ? answer.variables?.requestId ?? null : null}
            onAnswer={(requestId, a) => answer.mutate({ id: c.id, requestId, answer: a })}
          />
        )}
        {lookError && !undone && !(look.error instanceof HttpError && look.error.status === 429) && (
          <Banner tone="warn" icon={<TriangleAlertIcon />} testId="look-failed">
            <strong>The look failed.</strong> <span data-testid="look-error">{lookError}</span>
            <Button type="button" variant="outline" size="sm" className="mt-2 max-md:h-11" disabled={look.isPending} onClick={doLook} data-testid="look-again">Try the look again</Button>
          </Banner>
        )}
        <section aria-labelledby="ev-h" className="grid min-w-0 gap-2" data-testid="evidence">
          <h2 id="ev-h" className={H}><BarChart3Icon aria-hidden />Evidence</h2>
          {c.claim && <p className="text-sm" data-testid="claim">{c.claim}</p>}
          {evidence.length === 0 ? <p className="text-sm text-muted-foreground">No evidence was recorded.</p> : (
            <ul className="grid list-disc gap-1 pl-5 text-sm break-words">
              {shownFacts.map((e, i) => <li key={`${e.type}:${e.ref}:${i}`}>{e.fact || `${e.type} ${e.ref}`}</li>)}
            </ul>
          )}
          {evidence.length > FACTS_SHOWN && <p className="text-xs text-muted-foreground" data-testid="evidence-more">and {evidence.length - FACTS_SHOWN} more pieces of evidence</p>}
          <div className="flex flex-wrap gap-1.5">
            {links.slice(0, LINKS_SHOWN).map((l) => <EvidenceLink key={l.key} link={l} />)}
            {moreLinks > 0 && <span className={cn(CHIP_LINK, 'text-muted-foreground')} data-testid="evidence-more-links">{moreLinks} more</span>}
          </div>
        </section>
        <FactCheckPanel
          check={checkNow} running={running} linkedText={checkId == null ? c.linked_fact_checks[0] : undefined}
          runError={runCheck.isError ? msg(runCheck.error) : answerCheck.isError ? msg(answerCheck.error) : null} onRun={() => runCheck.mutate()}
          onAnswer={(allow) => answerCheck.mutate(allow)} answering={answerCheck.isPending}
        />
        <ProposalPanel c={c} repo={repo} creating={ticket.isPending} ticketError={ticket.isError && !claimGone ? msg(ticket.error) : null} onRetry={create} read={draftRead} onRead={() => setOpened(true)} />
        {c.ugly && (
          <section aria-labelledby="ug-h" className="grid gap-2 rounded-lg border-l-4 border-amber-500 bg-amber-50 p-3 dark:bg-amber-500/10" data-testid="ugly">
            <h2 id="ug-h" className={H}><TriangleAlertIcon aria-hidden />The ugly line</h2>
            <p className="text-sm break-words">{c.ugly}</p>
          </section>
        )}
        {c.state === 'applied' && !undone && <FollowThrough c={c} repo={repo} />}
        {c.state === 'closed' && (
          <p className="text-sm text-muted-foreground" data-testid="closed-note">
            Closed{c.outcome ? ` as ${c.outcome.replace('_', ' ')}` : ''} on {dayLabel(c.updated_at)}.
            {c.events.filter((e) => e.kind === 'dismissed' || e.to_state === 'closed').slice(-1).map((e) => e.why && <span key={e.id}> “{e.why}”</span>)}
          </p>
        )}
      </div>

      {!undone && (
        <footer className="grid max-h-[60dvh] shrink-0 gap-3 overflow-y-auto border-t bg-popover px-4 py-3 pb-3" data-testid="drawer-footer">
          <ActionsBar
            c={c} busy={accept.isPending || dismiss.isPending || ticket.isPending || look.isPending}
            dismissError={dismiss.isError ? msg(dismiss.error) : null} undoing={undo.isPending}
            acceptLocked={draft != null && !draftRead} onAccept={onAccept} onLook={doLook} onUndo={() => undo.mutate(c.id)}
            onDismiss={(reason) => dismiss.mutate({ id: c.id, reason })}
          />
        </footer>
      )}
    </>
  )
}

const FACTS_SHOWN = 5
const LINKS_SHOWN = 3
const CHIP_LINK = 'inline-flex min-h-8 items-center gap-1 rounded-full border px-2.5 text-xs max-md:min-h-11'
interface EvLink { key: string; to: string; label: string; Icon: LucideIcon }

/** A link chip to what the evidence points at: a run, a note. Anything else has no page to open. */
function linkOf(type: string, id: string, repo: string): EvLink | null {
  if (type === 'run' || type === 'step') {
    const [ticket, seq] = id.split('/')
    return ticket && seq ? { key: `${type}:${id}`, to: repoPath(repo, `/runs/${ticket}/${seq}`), label: `Run #${ticket}`, Icon: AlignLeftIcon } : null
  }
  if (type === 'note') return { key: `note:${id}`, to: `${repoPath(repo, '/knowledge')}?note=${encodeURIComponent(id)}`, label: `Note · ${id.split('/').pop()}`, Icon: BrainIcon }
  return null
}

function EvidenceLink({ link }: { link: EvLink }) {
  return <Link to={link.to} className={cn(CHIP_LINK, 'text-brand hover:bg-muted')}><link.Icon className="size-3" aria-hidden />{link.label}</Link>
}
