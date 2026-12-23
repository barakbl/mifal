import { useState } from 'react'
import { Link } from 'react-router'
import { toast } from 'sonner'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import type { Challenge, Ruling } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { Banner } from './Banners'
import { ChallengerHeader } from './ChallengerHeader'
import { ChallengerMark } from './ChallengerMark'
import { isFeatureOff, useChallenges, useDismissChallenge, useRevokeRuling, useRulings } from './hooks'
import { cardRef, casesNow, dayLabel, raisedAgain } from './lib'

const rulingRef = (id: number) => `ru-${String(id).padStart(2, '0')}`

function Row({ r, again, onRevoke, revoking, onKeep, keeping }: { r: Ruling; again: Challenge | undefined; onRevoke: () => void; revoking: boolean; onKeep: () => void; keeping: boolean }) {
  const repo = useRepoId()
  const revoked = r.revoked_at != null
  const now = casesNow(r, again)
  return (
    <li className={cn('grid gap-3 rounded-xl border bg-card p-4', again && 'border-red-300 ring-1 ring-red-300/60 dark:border-red-500/50 dark:ring-red-500/30')} data-testid={`ruling-${r.id}`} data-revoked={revoked} data-raised-again={again ? '' : undefined}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <span className="font-mono">
          {rulingRef(r.id)}
          {r.challenge_id != null && <> · from <Link to={repoPath(repo, `/challenger/${r.challenge_id}`)} className="text-brand hover:underline">{cardRef(r.challenge_id)}</Link></>} · kept {dayLabel(r.created_at)}
        </span>
        <span className="tabular-nums" data-testid="ruling-cases">{r.case_count} cases then{now != null && ` · ${now} now`}</span>
      </div>
      <p className="font-semibold">{r.subject || r.pattern_key}</p>
      <p className="text-sm">“{r.reason}”</p>
      {again && now != null && (
        <Banner tone="danger" icon={<ChallengerMark />} testId="ruling-again">
          <strong>Raised again: the cases more than doubled, from {r.case_count} to {now} in 30 days.</strong>{' '}
          <Link to={repoPath(repo, `/challenger/${again.id}`)} className="underline">{cardRef(again.id)}</Link> is open. Keep the ruling and the card is dismissed with your reason, or look at the cases first.
        </Banner>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {again && !revoked && (
          <>
            <Button type="button" size="sm" onClick={onKeep} disabled={keeping} data-testid="ruling-keep" className="max-md:h-11 max-md:w-full">Keep the ruling</Button>
            <Button variant="outline" size="sm" className="max-md:h-11 max-md:w-full" data-testid="ruling-look" render={<Link to={repoPath(repo, `/challenger/${again.id}`)} />}>Look at the {now} cases</Button>
          </>
        )}
        {revoked ? <span className="text-xs text-muted-foreground" data-testid="ruling-revoked">Revoked {dayLabel(r.revoked_at as string)}</span> : (
          <Button type="button" variant="ghost" size="sm" onClick={onRevoke} disabled={revoking} data-testid="ruling-revoke" className="text-destructive hover:text-destructive max-md:h-11 max-md:w-full">
            Revoke
          </Button>
        )}
      </div>
    </li>
  )
}

/** Your reasons for dismissing owner cards. Revoke one and the pattern can be raised again. */
export default function RulingsPage() {
  usePageTitle(['Rulings', 'Challenger'])
  const repo = useRepoId()
  const [showRevoked, setShowRevoked] = useState(false)
  const q = useRulings(repo, showRevoked)
  const owner = useChallenges(repo, 'owner')
  const revoke = useRevokeRuling(repo)
  const dismiss = useDismissChallenge(repo)
  const off = q.isError && isFeatureOff(q.error)
  const list = q.data ?? []
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-[55rem] px-4 py-6 sm:px-6 sm:py-8">
        <ChallengerHeader repo={repo} current="rulings" enabled={!off} />
        <div className="grid gap-3">
          {q.isPending ? <Skeleton className="h-40 w-full rounded-xl" aria-label="Loading rulings" /> : off ? (
            <p className="text-sm text-muted-foreground" data-testid="rulings-off">The Challenger is off. Turn it on from the Challenger page.</p>
          ) : q.isError ? (
            <LoadError title="Couldn’t load the rulings" error={q.error as Error} onRetry={() => void q.refetch()} retrying={q.isFetching} />
          ) : (
            <>
              <p className="text-sm text-muted-foreground">Your reasons for dismissing cards about you. Revoke one and the pattern can be raised again.</p>
              <label className="flex min-h-11 items-center gap-2 text-sm sm:min-h-0">
                <input type="checkbox" checked={showRevoked} onChange={(e) => setShowRevoked(e.target.checked)} data-testid="show-revoked" /> Show revoked
              </label>
              {list.length === 0 ? (
                <div className="grid justify-items-center gap-2 rounded-xl border border-dashed px-6 py-12 text-center" data-testid="rulings-empty">
                  <ChallengerMark className="size-8 text-muted-foreground" aria-hidden />
                  <h2 className="text-base font-semibold">No rulings yet</h2>
                  <p className="max-w-md text-sm text-muted-foreground">
                    A ruling is made when you dismiss a card about you, with your reason. That pattern is not raised again unless the facts change a lot.
                  </p>
                </div>
              ) : (
                <ul className="grid gap-3" data-testid="rulings-list">
                  {list.map((r) => <Row key={r.id} r={r} again={raisedAgain(r, owner.data ?? [])} revoking={revoke.isPending} keeping={dismiss.isPending}
                    onKeep={() => { const a = raisedAgain(r, owner.data ?? []); if (a) dismiss.mutate({ id: a.id, reason: r.reason }, { onSuccess: () => toast.success(`${cardRef(a.id)} dismissed, the ruling stands`), onError: (e) => toast.error('Could not dismiss the card', { description: e.message }) }) }}
                    onRevoke={() => revoke.mutate(r.id, { onSuccess: () => toast.success(`${rulingRef(r.id)} revoked`), onError: (e) => toast.error('Could not revoke', { description: e.message }) })} />)}
                </ul>
              )}
            </>
          )}
        </div>
      </main>
    </div>
  )
}
