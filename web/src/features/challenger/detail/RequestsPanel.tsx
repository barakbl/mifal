import { CheckIcon, GlobeIcon, LoaderCircleIcon, WalletIcon, XIcon } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import type { ChallengeRequest } from '@/lib/api/types'
import { dayLabel } from '../lib'

const STATE_LABEL: Record<ChallengeRequest['state'], string> = { open: 'Waiting for you', allowed: 'Allowed', denied: 'Denied', failed: 'Could not be used' }

/** What the look asked the owner for (#1264). The URL is shown whole, as plain text: never shortened, never a link that opens by itself. */
export function RequestsPanel({ requests, busy, error, answering, onAnswer, canRetry = false, retrying = false, onRetry }: {
  requests: ChallengeRequest[]
  busy: boolean
  error: string | null
  /** the request whose answer is on its way */
  answering: number | null
  onAnswer: (requestId: number, answer: 'allow' | 'deny') => void
  /** all answered and something allowed, but the second look did not run: it can be run again */
  canRetry?: boolean
  retrying?: boolean
  onRetry?: () => void
}) {
  const open = requests.filter((r) => r.state === 'open').length
  const label = (r: ChallengeRequest) => (r.kind === 'web_page' ? `reading ${r.url}` : `up to $${(r.amount_usd ?? 0).toFixed(2)} for the next look`)
  const looking = answering != null && open === 1
  return (
    <section aria-labelledby="rq-h" className="grid gap-3 rounded-xl border bg-card p-4" data-testid="requests">
      <div className="grid gap-1">
        <h2 id="rq-h" className="text-sm font-semibold">The Challenger asks</h2>
        <p className="text-xs text-muted-foreground">
          {open > 0
            ? 'It could not settle this from the files. Allow what you are comfortable with; after the last answer, one more look runs if you allowed anything. An answer cannot be changed.'
            : 'Answered. Nothing more is asked.'}
        </p>
      </div>
      <ul className="grid gap-3">
        {requests.map((r) => (
          <li key={r.id} className="grid gap-2 rounded-lg border p-3" data-testid="request" data-state={r.state} data-kind={r.kind}>
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              {r.kind === 'web_page' ? <GlobeIcon aria-hidden className="size-4" /> : <WalletIcon aria-hidden className="size-4" />}
              <span>{r.kind === 'web_page' ? 'Read one web page' : 'More budget for the next look'}</span>
              <Badge variant={r.state === 'open' ? 'default' : 'outline'} data-testid="request-state">{STATE_LABEL[r.state]}</Badge>
            </div>
            {r.kind === 'web_page' ? (
              <code className="rounded bg-muted px-2 py-1.5 font-mono text-xs break-all whitespace-pre-wrap select-all" data-testid="request-url">{r.url}</code>
            ) : (
              <p className="text-lg font-semibold tabular-nums" data-testid="request-amount">${(r.amount_usd ?? 0).toFixed(2)} <span className="text-sm font-normal text-muted-foreground">at most, for one look</span></p>
            )}
            {r.why && <p className="text-sm break-words" data-testid="request-why">{r.why}</p>}
            {r.state === 'failed' && r.reason && <p className="text-sm break-words text-destructive" data-testid="request-reason">{r.reason}</p>}
            {r.state !== 'open' && r.answered_at && (
              <p className="text-xs text-muted-foreground" data-testid="request-answered">{r.answered_by ? `${r.answered_by}, ` : ''}{dayLabel(r.answered_at)}</p>
            )}
            {r.state === 'open' && (
              <div className="flex flex-col gap-2 sm:flex-row">
                <Button type="button" onClick={() => onAnswer(r.id, 'allow')} disabled={busy} aria-busy={answering === r.id || undefined} aria-label={`Allow ${label(r)}`} data-testid="request-allow" className="max-md:h-11 max-md:w-full">
                  {answering === r.id ? <LoaderCircleIcon aria-hidden className="animate-spin" /> : <CheckIcon aria-hidden />}Allow
                </Button>
                <Button type="button" variant="outline" onClick={() => onAnswer(r.id, 'deny')} disabled={busy} aria-label={`Deny ${label(r)}`} data-testid="request-deny" className="max-md:h-11 max-md:w-full">
                  <XIcon aria-hidden />Deny
                </Button>
              </div>
            )}
          </li>
        ))}
      </ul>
      {looking && <p role="status" className="text-sm text-muted-foreground" data-testid="request-looking">Looking again with what you allowed. This can take a few minutes; you can leave this page.</p>}
      {retrying && <p role="status" className="text-sm text-muted-foreground" data-testid="request-looking">Running the second look. This can take a few minutes; you can leave this page.</p>}
      {canRetry && (
        <div className="grid gap-2" data-testid="request-retry">
          <p className="text-sm">The second look did not run. What you allowed is still allowed.</p>
          <Button type="button" onClick={onRetry} disabled={busy} className="max-md:h-11 max-md:w-full" data-testid="request-retry-button">Run the second look</Button>
        </div>
      )}
      {error && <p role="alert" className="text-sm text-destructive" data-testid="request-error">{error}</p>}
    </section>
  )
}
