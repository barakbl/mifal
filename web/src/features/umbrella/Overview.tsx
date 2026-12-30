// The top of the page while the umbrella runs: the one line, the promises, and the money with "Raise the limit" (#1535).
import { useState } from 'react'
import { LoaderCircleIcon, TriangleAlertIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ConfirmSheet } from '@/components/confirm-sheet'
import type { UmbrellaResult } from '@/lib/api/types'
import { useUmbrellaActions } from './hooks'
import { usd } from './lib'

function RaiseLimit({ n, result }: { n: number; result: UmbrellaResult }) {
  const { limit } = useUmbrellaActions(n)
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const now = result.limit_usd ?? 0
  const value = Number(text)
  const bad = !Number.isFinite(value) || value <= now || value > 10000
  const submit = () =>
    limit.mutate(value, {
      onSuccess: () => { setOpen(false); toast.success(`The limit is now ${usd(value)}`) },
    })
  return (
    <>
      <Button variant="outline" size="sm" className="max-md:h-11" data-testid="raise-limit" onClick={() => { setText(String(Math.ceil(now * 1.5))); limit.reset(); setOpen(true) }}>
        Raise the limit
      </Button>
      <ConfirmSheet
        open={open} title="Raise the limit" confirmLabel="Raise the limit" pendingLabel="Raising…" pending={limit.isPending}
        confirmDisabled={bad} testId="raise-limit-sheet" confirmTestId="raise-limit-confirm"
        description={`The limit is ${usd(now)} and ${usd(result.spent_usd)} is used. Only you can change it.`}
        onConfirm={submit} onCancel={() => setOpen(false)}
      >
        <div className="space-y-1.5">
          <Label htmlFor="new-limit">New limit in dollars</Label>
          <Input id="new-limit" type="number" inputMode="decimal" min={now} step="1" value={text} onChange={(e) => setText(e.target.value)} data-testid="raise-limit-input"
            aria-invalid={bad} aria-describedby="new-limit-help" />
          <p id="new-limit-help" className={`text-xs ${bad ? 'text-status-fail-text' : 'text-muted-foreground'}`}>
            {bad ? `Give a number higher than ${usd(now)}, up to $10000.` : 'Work that was held starts again.'}
          </p>
          {limit.isError && <p role="alert" className="text-xs text-status-fail-text break-words">{(limit.error as Error).message}</p>}
        </div>
      </ConfirmSheet>
    </>
  )
}

export function Overview({ n, result }: { n: number; result: UmbrellaResult }) {
  const p = result.promises
  const stopped = result.phase === 'stuck'
  const running = !stopped && !result.on_hold && result.phase !== 'done' && result.phase !== 'your_turn'
  const near = result.limit_usd != null && result.limit_usd > 0 && result.spent_usd / result.limit_usd >= 0.8
  return (
    <section aria-label="Where it is" className="space-y-3" data-testid="umbrella-overview">
      <p
        role="status" data-testid="umbrella-now"
        className={`flex items-start gap-2 rounded-lg border px-3 py-2.5 text-sm font-medium break-words ${stopped ? 'border-status-fail/40 bg-status-fail/10 text-status-fail-text' : 'bg-card'}`}
      >
        {stopped ? <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden /> : running ? <LoaderCircleIcon className="mt-0.5 size-4 shrink-0 animate-spin motion-reduce:animate-none text-status-active-text" aria-hidden /> : null}
        <span className="min-w-0">{result.now}</span>
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-lg border bg-card px-3 py-2.5" data-testid="umbrella-promises">
          <h3 className="text-xs font-medium text-muted-foreground">Promises</h3>
          {p ? (
            <>
              <p className="text-base font-semibold" data-testid="promises-count">{p.met} of {p.total} met</p>
              <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-muted" role="presentation">
                <div className="h-full bg-status-ok" style={{ width: `${p.total ? Math.round((p.met / p.total) * 100) : 0}%` }} />
              </div>
              <p className="mt-1.5 text-xs text-muted-foreground">
                {p.checked_at ? `Checked at ${p.checked_at}.` : ''}
                {p.built > 0 ? ` ${p.built} more ${p.built === 1 ? 'is' : 'are'} built and wait${p.built === 1 ? 's' : ''} for the gate.` : ''}
                {p.person > 0 ? ` ${p.person} for you to look at.` : ''}
                {p.unchecked > 0 ? ` ${p.unchecked} not checked.` : ''}
              </p>
            </>
          ) : (
            <p className="text-sm text-muted-foreground">The contract is being written. The promises show up when it is locked.</p>
          )}
        </div>
        <div className="rounded-lg border bg-card px-3 py-2.5" data-testid="umbrella-money">
          <h3 className="text-xs font-medium text-muted-foreground">Money</h3>
          <p className="text-base font-semibold" data-testid="money-line">
            {usd(result.spent_usd)} used{result.expected_usd != null ? `, about ${usd(result.expected_usd)} expected` : ''}
            {result.limit_usd != null ? `, limit ${usd(result.limit_usd)}` : ''}
          </p>
          {near && <p className="mt-1 text-xs font-medium text-status-warn-text">The limit is near: new work stops at 85%.</p>}
          {result.phase !== 'done' && result.limit_usd != null && <div className="mt-2"><RaiseLimit n={n} result={result} /></div>}
        </div>
      </div>
    </section>
  )
}
