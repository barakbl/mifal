import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ArrowLeftIcon, LogOutIcon, SquareIcon } from 'lucide-react'
import { ConfirmSheet } from '@/components/confirm-sheet'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { usePageTitle } from '@/hooks/use-page-title'
import { api, HttpError, qk } from '@/lib/api/client'
import { isDailyFinal } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { Composer } from './Composer'
import { ConnectionBanner } from './ConnectionBanner'
import { useDailyUser } from './identity'
import { ParticipantStrip } from './ParticipantStrip'
import { Transcript } from './Transcript'
import { useDailyStream } from './useDailyStream'

/** One daily, live: the strip of agents, the chat stream and the box to post. Leaving and coming back resumes. */
export default function DailyLivePage() {
  usePageTitle(['Daily'])
  const repo = useRepoId()
  const id = Number(useParams().id)
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [user] = useDailyUser()
  const { view, live, connection, isLoading, error, refetch } = useDailyStream(repo, id, user.user_id)
  const [confirmEnd, setConfirmEnd] = useState(false)
  const who = { user_id: user.user_id, name: user.name }
  const back = repoPath(repo, '/daily')

  // joining is idempotent; a 409 `not_running` means the daily is over and the page just reads it
  const join = useMutation({ mutationFn: () => api.joinDaily(repo, id, who) })
  const joinFailed = join.isError && !(join.error instanceof HttpError && join.error.status === 409)
  useOnceWhen(view != null && !isDailyFinal(view.state.status), () => join.mutate())

  const leave = useMutation({
    mutationFn: () => api.leaveDaily(repo, id, who).catch((e) => { if (!(e instanceof HttpError && e.status === 409)) throw e }),
    onSuccess: () => navigate(back),
  })
  const end = useMutation({
    mutationFn: () => api.endDaily(repo, id, who),
    onSettled: () => { setConfirmEnd(false); void qc.invalidateQueries({ queryKey: qk.dailyPreview(repo) }) },
  })

  const status = live.state.status
  const over = isDailyFinal(status) || status === 'summarizing'
  return (
    <div className="flex flex-col bg-background max-md:fixed max-md:inset-x-0 max-md:top-0 max-md:h-[calc(var(--vvh,100dvh)-var(--tabbar-h,0px))] max-md:pr-(--safe-right) max-md:pl-(--safe-left) md:h-dvh" data-testid="daily-live">
      <SiteHeader />
      <div className="flex min-h-11 shrink-0 items-center gap-2 border-b px-4 py-1.5">
        <Button variant="ghost" size="icon" aria-label="Back to Daily" className="max-md:size-11" onClick={() => navigate(back)}><ArrowLeftIcon /></Button>
        <h2 className="text-base font-semibold">Daily</h2>
        {!over && <span className="rounded-full border border-brand/40 bg-brand/10 px-2 py-0.5 text-xs text-brand" data-testid="daily-live-pill">{status === 'starting' ? 'Starting' : 'Live'}</span>}
        <div className="ml-auto flex items-center gap-2">
          <Button variant="outline" size="sm" className="max-md:h-11" data-testid="daily-leave" disabled={leave.isPending} onClick={() => leave.mutate()}>
            <LogOutIcon /> Leave
          </Button>
          {!over && (
            <Button variant="outline" size="sm" className="max-md:h-11" data-testid="daily-end" onClick={() => setConfirmEnd(true)}>
              <SquareIcon /> End daily
            </Button>
          )}
        </div>
      </div>

      {isLoading && (
        <div className="space-y-3 p-4" role="status" aria-label="Loading the daily" data-testid="daily-live-loading">
          <Skeleton className="h-12 w-full" /><Skeleton className="h-16 w-2/3" /><Skeleton className="h-24 w-3/4" />
        </div>
      )}
      {error && !view && (
        <div className="p-4"><LoadError title="Could not open the daily" error={error} onRetry={() => void refetch()} retrying={false} testId="daily-live-error" /></div>
      )}
      {view && (
        <>
          <ParticipantStrip participants={view.participant_list} entries={live.entries} state={live.state} />
          <ConnectionBanner connection={connection} status={status} />
          <Transcript entries={live.entries} state={live.state} userId={user.user_id} userName={user.name} starting={status === 'starting'} />
          <Composer
            participants={view.participant_list} disabled={over}
            onSend={async (text) => { await api.postDailyMessage(repo, id, who, text) }}
          />
        </>
      )}
      {joinFailed && !over && (
        <div role="status" className="flex flex-wrap items-center gap-2 border-t bg-muted px-4 py-2 text-sm text-muted-foreground" data-testid="daily-join-error">
          Could not join the daily. You can read it, but your messages may not arrive.
          <Button variant="outline" size="sm" className="max-md:h-11" disabled={join.isPending} onClick={() => join.mutate()}>Retry</Button>
        </div>
      )}
      {leave.isError && <p role="alert" className="px-4 pb-2 text-sm text-destructive" data-testid="daily-leave-error">Could not leave. Try again.</p>}
      {end.isError && <p role="alert" className="px-4 pb-2 text-sm text-destructive">Could not end the daily. {end.error.message}</p>}
      <ConfirmSheet
        open={confirmEnd} title="End the daily?" description="The scrum master stops asking and writes the summary. Everyone in the daily sees it end."
        confirmLabel="End daily" pendingLabel="Ending…" tone="destructive" pending={end.isPending} testId="daily-end-confirm"
        onConfirm={() => end.mutate()} onCancel={() => setConfirmEnd(false)}
      />
    </div>
  )
}

/** Runs `fn` once, the first time `ready` is true. */
function useOnceWhen(ready: boolean, fn: () => void) {
  const done = useRef(false)
  useEffect(() => {
    if (ready && !done.current) {
      done.current = true
      fn()
    }
  })
}
