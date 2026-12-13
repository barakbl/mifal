import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { GlobeIcon, LoaderCircleIcon, SendIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { toChoices, WebHostChoices, type WebPick } from '@/features/review/WebHostChoices'
import { api, qk } from '@/lib/api/client'
import type { RunRecord } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

/** The server holds a call this long unless `web_access.hold_minutes` says otherwise (the client is not told the setting). */
export const DEFAULT_HOLD_MINUTES = 10

/** When the oldest held request stops waiting (its time plus the hold), or null (plan hosts are not held). */
export function holdUntil(open: Array<{ source: string; created_at: string }>): Date | null {
  const times = open.filter((q) => q.source === 'hook').map((q) => Date.parse(q.created_at)).filter((t) => !Number.isNaN(t))
  return times.length ? new Date(Math.min(...times) + DEFAULT_HOLD_MINUTES * 60_000) : null
}

/** #713: the hosts an agent asked for while the run is going (the call is held up to the hold time, or the Plan listed
 * them). A parked run shows the same screen in its "Web access" review step instead. */
export function WebAccessBanner({ record }: { record: RunRecord }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const open = (record.web_requests ?? []).filter((q) => q.status === 'open')
  // a live request has no default: the owner picks for every host, so one tap on Send never grants access by itself
  const [picks, setPicks] = useState<Record<string, WebPick>>({})
  // the ids this banner already answered: Send stays off until the refetch drops them (a double send is not possible)
  const [sentKey, setSentKey] = useState<string | null>(null)
  const key = open.map((q) => q.id).join(',')
  const number = record.issue?.number
  const send = useMutation({
    mutationFn: async () => {
      if (number === undefined) throw new Error('This run has no issue')
      await api.answerWebAccess(repo, number, { answers: toChoices(open, picks) })
    },
    onSuccess: () => {
      toast.success('Answer sent')
      setSentKey(key)
      setPicks({})
      void qc.invalidateQueries({ queryKey: qk.run(repo, record.ticket, record.seq) })
    },
    onError: (e) => toast.error('Could not send your answer', { description: e instanceof Error ? e.message : undefined }),
  })
  const live = record.status === 'running' || record.status === 'queued'
  if (!live || open.length === 0 || number === undefined) return null
  const held = holdUntil(open)
  // hide the line once the (default) hold time has passed: a past time would mislead
  const until = held && held.getTime() > Date.now() ? held : null
  const answered = open.every((q) => picks[q.host] !== undefined)
  const sent = sentKey === key
  return (
    <section className="space-y-3 rounded-xl border border-status-warn/30 bg-status-warn/10 p-4" data-testid="web-access-banner" aria-label="Web access request">
      <h2 className="flex items-center gap-2 text-sm font-semibold"><GlobeIcon className="size-4" aria-hidden /> An agent asks to read {open.length === 1 ? 'a web host' : `${open.length} web hosts`}</h2>
      {until && (
        <p className="text-xs text-muted-foreground" data-testid="web-access-hold">
          The agent’s call waits until about {until.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })} (the default hold; the repo setting may differ), then the step pauses until you answer.
        </p>
      )}
      <WebHostChoices hosts={open} picks={picks} onChange={setPicks} disabled={send.isPending || sent} />
      <div className="flex flex-wrap items-center gap-3">
        <Button className="max-md:h-11" onClick={() => send.mutate()} disabled={send.isPending || sent || !answered} data-testid="web-access-send">
          {send.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : <SendIcon aria-hidden />} Send answer
        </Button>
        {!answered && !sent && <span className="text-xs text-muted-foreground" data-testid="web-access-pick">Choose an answer for every host.</span>}
      </div>
    </section>
  )
}
