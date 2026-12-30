// The bar at the bottom of the owner's page: one main button (#1535). Nothing chosen: "Approve and merge". Something chosen
// (or own words): "Fix N chosen" with a field for the words. A refusal stays in the bar, and the choice and the words stay.
import { useState } from 'react'
import { CheckIcon, WrenchIcon } from 'lucide-react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { ConfirmSheet } from '@/components/confirm-sheet'
import type { UmbrellaResult } from '@/lib/api/types'
import { useUmbrellaActions } from './hooks'
import { MAX_ROWS, barMode, fixLabel, openRemarks, plural } from './lib'

export function DecisionBar({
  n, result, rows, words, onWords, onSent,
}: { n: number; result: UmbrellaResult; rows: string[]; words: string; onWords: (w: string) => void; onSent: () => void }) {
  const { fix, approve } = useUmbrellaActions(n)
  const [wordsOpen, setWordsOpen] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [error, setError] = useState('')
  const mode = barMode(rows.length, words)
  const showWords = rows.length > 0 || wordsOpen || words.trim() !== ''
  const busy = fix.isPending || approve.isPending
  const tooMany = rows.length > MAX_ROWS
  const open = result.problems.filter((p) => p.state === 'not_met').length + result.not_met.length
  const notRun = result.problems.filter((p) => p.state === 'not_checked').length
  const remarks = result.remarks.length
  const confirmText = [
    `The final PR${result.pr ? ` #${result.pr}` : ''} goes into the merge line.`,
    open > 0 ? `${plural(open, 'problem is', 'problems are')} still open and will merge with it.` : remarks === 0 ? 'Nothing is open.' : '',
    remarks > 0 ? openRemarks(remarks) : '',
    notRun > 0 ? `${plural(notRun, 'check was', 'checks were')} not run.` : '',
  ].filter(Boolean).join(' ')
  const send = (r: string[], text: string) => {
    setError('')
    fix.mutate({ rows: r, words: text }, {
      onSuccess: () => { onSent(); setWordsOpen(false); toast.success(r.length || text.trim() ? 'Sent back to the work' : 'Checking again') },
      onError: (e) => setError((e as Error).message),
    })
  }
  return (
    <div
      data-testid="decision-bar" role="region" aria-label="Your decision"
      className="sticky bottom-0 z-20 -mx-4 border-t bg-background/95 px-4 pt-2.5 pb-[max(0.75rem,var(--safe-bottom))] shadow-[0_-6px_16px_-10px_rgb(0_0_0/0.35)] backdrop-blur max-md:bottom-[var(--sheet-bar-bottom,calc(3.5rem+var(--safe-bottom)))] sm:-mx-6 sm:px-6"
    >
      <div className="mx-auto flex max-w-3xl flex-col gap-2">
        {error && <p role="alert" data-testid="bar-error" className="rounded-md border border-status-fail/40 bg-status-fail/10 px-2.5 py-1.5 text-sm break-words text-status-fail-text">{error}</p>}
        {mode === 'approve' && !result.can_approve && result.approve_blocked && (
          <p data-testid="approve-blocked" className="text-sm text-muted-foreground break-words">Approve is not possible yet: {result.approve_blocked}.</p>
        )}
        {showWords && (
          <div className="space-y-1">
            <label htmlFor="umbrella-words" className="text-xs font-medium text-muted-foreground">Your own words{rows.length > 0 ? ' (optional)' : ''}</label>
            <Textarea id="umbrella-words" rows={2} maxLength={4000} value={words} onChange={(e) => onWords(e.target.value)} data-testid="bar-words"
              placeholder="What should be different?" className="max-h-32 min-h-0 resize-y" />
          </div>
        )}
        {tooMany && <p id="bar-too-many" data-testid="bar-too-many" className="text-sm text-status-fail-text break-words">Choose up to {MAX_ROWS}</p>}
        <div className="flex flex-wrap items-center gap-2">
          {mode === 'fix' ? (
            <Button
              className="max-md:h-11 max-md:flex-1" disabled={busy || tooMany} onClick={() => send(rows, words)} data-testid="bar-main" data-mode="fix"
              aria-describedby={tooMany ? 'bar-too-many' : undefined}
            >
              <WrenchIcon aria-hidden /> {fixLabel(rows.length)}
            </Button>
          ) : (
            <Button className="max-md:h-11 max-md:flex-1" disabled={!result.can_approve || busy} onClick={() => setConfirm(true)} data-testid="bar-main" data-mode="approve">
              <CheckIcon aria-hidden /> Approve and merge
            </Button>
          )}
          {mode === 'approve' && !wordsOpen && (
            <Button variant="outline" className="max-md:h-11" disabled={busy} onClick={() => setWordsOpen(true)} data-testid="bar-something-else">Something else</Button>
          )}
          {mode === 'approve' && !result.can_approve && (
            <Button variant="outline" className="max-md:h-11" disabled={busy} onClick={() => send([], '')} data-testid="bar-check-again">Check again</Button>
          )}
        </div>
      </div>
      <ConfirmSheet
        open={confirm} title="Approve and merge?" confirmLabel="Approve and merge" pendingLabel="Approving…" pending={approve.isPending}
        testId="approve-sheet" confirmTestId="approve-confirm"
        description={confirmText}
        onCancel={() => setConfirm(false)}
        onConfirm={() => approve.mutate(undefined, {
          onSuccess: () => { setConfirm(false); toast.success('Approved: the final PR is in the merge line') },
          onError: (e) => { setConfirm(false); setError((e as Error).message) },
        })}
      >
        {result.pr_url && <a href={result.pr_url} target="_blank" rel="noreferrer" className="text-sm font-medium underline underline-offset-2 break-all">Open the PR on GitHub</a>}
      </ConfirmSheet>
    </div>
  )
}
