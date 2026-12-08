import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2Icon, CircleAlertIcon, Loader2Icon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { api, qk } from '@/lib/api/client'
import type { AcceptanceStatus, DesignAcceptance } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

const LABEL: Record<AcceptanceStatus, string> = {
  none: 'Design acceptance has not run yet',
  running: 'Design acceptance is running',
  pass: 'Design acceptance passed',
  fail: 'Design acceptance found problems',
  error: 'Design acceptance could not run',
  accepted: 'Accepted as is',
}

/** The design acceptance of a design umbrella: the result, the broken flows, "Run again" and "Accept as is". */
export function AcceptanceSection({ number, acceptance }: { number: number; acceptance: DesignAcceptance }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState('')
  const done = { onSuccess: () => { setAsking(false); void qc.invalidateQueries({ queryKey: qk.issue(repo, number) }) } }
  const accept = useMutation({ mutationFn: () => api.acceptAsIs(repo, number, reason.trim()), ...done })
  const rerun = useMutation({ mutationFn: () => api.runAcceptance(repo, number), ...done })
  const { status } = acceptance
  const broken = acceptance.flows.filter((f) => !f.ok)
  const blocking = acceptance.findings.filter((f) => f.severity === 'blocking')
  const open = status === 'fail' || status === 'error' || status === 'none'
  const Icon = status === 'running' ? Loader2Icon : status === 'pass' || status === 'accepted' ? CheckCircle2Icon : CircleAlertIcon
  return (
    <section aria-labelledby="acceptance-h" data-testid="issue-sheet-acceptance" className="flex flex-col gap-2">
      <h3 id="acceptance-h" className="flex items-center gap-1.5 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
        <Icon className={status === 'running' ? 'size-3.5 animate-spin' : 'size-3.5'} aria-hidden /> Design acceptance
      </h3>
      <p className="text-sm" data-testid="acceptance-status">
        {LABEL[status]}
        {status === 'fail' && acceptance.fix_ticket != null && <> — fix ticket #{acceptance.fix_ticket} is open; the umbrella closes when it passes.</>}
        {status === 'accepted' && acceptance.accepted_reason && <>: {acceptance.accepted_reason}</>}
      </p>
      {status === 'error' && acceptance.error && <p className="text-sm break-words text-muted-foreground">{acceptance.error}</p>}
      {(broken.length > 0 || blocking.length > 0) && (
        <ul className="list-disc space-y-1 pl-5 text-sm break-words" data-testid="acceptance-problems">
          {broken.map((f) => <li key={f.id}>{f.title}</li>)}
          {blocking.map((f, i) => <li key={`b${i}`}>{f.screen}: {f.text}</li>)}
        </ul>
      )}
      {open && !asking && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" disabled={rerun.isPending} onClick={() => rerun.mutate()}>Run again</Button>
          <Button size="sm" variant="outline" onClick={() => setAsking(true)}>Accept as is</Button>
        </div>
      )}
      {asking && (
        <div className="flex flex-col gap-2">
          <Textarea aria-label="Reason for accepting as is" placeholder="Why is this fine as it is?" value={reason} onChange={(e) => setReason(e.target.value)} />
          <div className="flex flex-wrap gap-2">
            <Button size="sm" disabled={!reason.trim() || accept.isPending} onClick={() => accept.mutate()}>Confirm: accept as is</Button>
            <Button size="sm" variant="ghost" onClick={() => setAsking(false)}>Cancel</Button>
          </div>
        </div>
      )}
      {(accept.isError || rerun.isError) && <p role="alert" className="text-sm text-destructive">{String((accept.error ?? rerun.error) as Error)}</p>}
    </section>
  )
}
