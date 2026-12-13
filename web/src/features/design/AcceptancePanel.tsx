// The design acceptance of a design umbrella on the web (#768): what the last check found (flows, findings, screenshots) and
// "Accept as is" with a required reason, so the owner needs no terminal (`mifal issue accept-design`).
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { CircleAlertIcon, CircleCheckIcon, CircleXIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Textarea } from '@/components/ui/textarea'
import { acceptanceShotUrl, api, qk } from '@/lib/api/client'
import { useRepoId } from '@/lib/repo'

/** The statuses in which the check did not pass and the owner can still take the design as it is. */
export const ACCEPTABLE = ['failed', 'blocked', 'error', 'exhausted'] as const

const TITLE: Record<string, string> = {
  failed: 'The design acceptance found problems',
  blocked: 'The design acceptance is blocked',
  error: 'The design acceptance hit an error',
  exhausted: 'The design acceptance ran out of tries',
}

export function AcceptancePanel({ number, open: umbrellaOpen = true }: { number: number; open?: boolean }) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const [asking, setAsking] = useState(false)
  const [reason, setReason] = useState('')
  const q = useQuery({
    queryKey: qk.designAcceptance(repo, number),
    queryFn: () => api.getDesignAcceptance(repo, number),
    enabled: umbrellaOpen,
    retry: false,
  })
  const accept = useMutation({
    mutationFn: (text: string) => api.acceptDesign(repo, number, text),
    onSuccess: () => {
      setAsking(false)
      setReason('')
      toast.success(`Design #${number} accepted as it is`)
      void qc.invalidateQueries({ queryKey: qk.designAcceptance(repo, number) })
      void qc.invalidateQueries({ queryKey: qk.issue(repo, number) })
    },
  })
  const data = q.data
  const status = data?.status
  if (!data || !status || !(ACCEPTABLE as readonly string[]).includes(status)) return null
  const files = data.files ?? []
  const flows = data.flows ?? []
  const findings = data.findings ?? []
  const ok = reason.trim().length > 0
  return (
    <section aria-label="Design acceptance" data-testid="acceptance-panel" className="flex flex-col gap-3 rounded-xl border border-status-warn-text/30 p-3.5 text-sm">
      <h3 className="flex items-center gap-1.5 font-medium"><CircleAlertIcon className="size-4 text-status-warn-text" aria-hidden /> {TITLE[status]}</h3>
      {flows.length > 0 && (
        <ul className="space-y-1 text-xs" data-testid="acceptance-flows">
          {flows.map((f) => (
            <li key={f.flow_id} className="flex items-start gap-1.5">
              {f.reached ? <CircleCheckIcon className="mt-0.5 size-3.5 shrink-0 text-status-ok-text" aria-label="Reached" /> : <CircleXIcon className="mt-0.5 size-3.5 shrink-0 text-status-fail-text" aria-label="Not reached" />}
              <span className="min-w-0 break-words">{f.title}{f.note ? `: ${f.note}` : ''}</span>
            </li>
          ))}
        </ul>
      )}
      {findings.length > 0 && (
        <ul className="space-y-1 text-xs" data-testid="acceptance-findings">
          {findings.map((f, i) => <li key={i} className="break-words"><span className="font-medium">{f.severity}</span> · {f.screen} {f.state}: {f.text}</li>)}
        </ul>
      )}
      {files.length > 0 && (
        <ul className="grid grid-cols-2 gap-2" data-testid="acceptance-shots">
          {files.map((f) => (
            <li key={f} className="min-w-0">
              <a href={acceptanceShotUrl(repo, number, f)} target="_blank" rel="noreferrer noopener" className="block overflow-hidden rounded-lg border max-md:min-h-11">
                <img src={acceptanceShotUrl(repo, number, f)} alt={f} loading="lazy" className="aspect-[4/3] w-full object-cover object-top" />
              </a>
            </li>
          ))}
        </ul>
      )}
      <div>
        <Button variant="outline" size="sm" className="max-md:h-11" data-testid="acceptance-accept" onClick={() => setAsking(true)}>Accept as is</Button>
      </div>
      <Dialog open={asking} onOpenChange={(o) => { if (!accept.isPending) setAsking(o) }}>
        <DialogContent data-testid="acceptance-dialog">
          <DialogHeader>
            <DialogTitle>Accept the design as it is?</DialogTitle>
            <DialogDescription>The umbrella closes without the acceptance passing. Your reason is kept and posted on the issue.</DialogDescription>
          </DialogHeader>
          <label htmlFor="acceptance-reason" className="text-sm font-medium">Why accept it?</label>
          <Textarea id="acceptance-reason" data-testid="acceptance-reason" rows={3} value={reason} maxLength={2000} onChange={(e) => setReason(e.target.value)} />
          {accept.error && <p role="alert" className="text-sm text-status-fail-text">{accept.error instanceof Error ? accept.error.message : 'Could not accept the design.'}</p>}
          <DialogFooter>
            <Button variant="ghost" className="max-md:h-11" disabled={accept.isPending} onClick={() => setAsking(false)}>Cancel</Button>
            <Button className="max-md:h-11" data-testid="acceptance-confirm" disabled={!ok || accept.isPending} onClick={() => accept.mutate(reason.trim())}>
              {accept.isPending ? 'Accepting…' : 'Accept as is'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  )
}
