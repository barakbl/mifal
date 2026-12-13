import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { GlobeIcon, LoaderCircleIcon, SendIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { defaultPicks, toChoices, WebHostChoices, type WebPick } from '@/features/review/WebHostChoices'
import { api, qk } from '@/lib/api/client'
import type { RunRecord } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

/** #713: the hosts an agent asked for while the run is going (the call is held up to the hold time, or the Plan listed
 * them). A parked run shows the same screen in its "Web access" review step instead. */
export function WebAccessBanner({ record }: { record: RunRecord }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const open = (record.web_requests ?? []).filter((q) => q.status === 'open')
  const [picks, setPicks] = useState<Record<string, WebPick>>({})
  const number = record.issue?.number
  const send = useMutation({
    mutationFn: async () => {
      if (number === undefined) throw new Error('This run has no issue')
      await api.answerWebAccess(repo, number, { answers: toChoices(open, { ...defaultPicks(open), ...picks }) })
    },
    onSuccess: () => {
      toast.success('Answer sent')
      void qc.invalidateQueries({ queryKey: qk.run(repo, record.ticket, record.seq) })
    },
    onError: (e) => toast.error('Could not send your answer', { description: e instanceof Error ? e.message : undefined }),
  })
  const live = record.status === 'running' || record.status === 'queued'
  if (!live || open.length === 0 || number === undefined) return null
  return (
    <section className="space-y-3 rounded-xl border border-status-warn/30 bg-status-warn/10 p-4" data-testid="web-access-banner" aria-label="Web access request">
      <h2 className="flex items-center gap-2 text-sm font-semibold"><GlobeIcon className="size-4" aria-hidden /> An agent asks to read {open.length === 1 ? 'a web host' : `${open.length} web hosts`}</h2>
      <WebHostChoices hosts={open} picks={{ ...defaultPicks(open), ...picks }} onChange={setPicks} disabled={send.isPending} />
      <Button className="max-md:h-11" onClick={() => send.mutate()} disabled={send.isPending} data-testid="web-access-send">
        {send.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : <SendIcon aria-hidden />} Send answer
      </Button>
    </section>
  )
}
