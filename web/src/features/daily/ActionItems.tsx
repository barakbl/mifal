import { useState } from 'react'
import { Link } from 'react-router'
import { EyeIcon, Loader2Icon, TicketPlusIcon, Trash2Icon } from 'lucide-react'
import { ConfirmSheet } from '@/components/confirm-sheet'
import { Button } from '@/components/ui/button'
import { useIsMobile } from '@/hooks/use-mobile'
import type { DailyItem, DailyItemRequest, DailyStatus } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { useDecideItem } from './hooks'
import { TicketPicker } from './TicketPicker'

function Decided({ repo, item }: { repo: string; item: DailyItem }) {
  if (item.status === 'ticket') {
    return (
      <p className="text-sm font-medium" data-testid="daily-item-state">
        Opened as{' '}
        {item.url ? <a className="text-primary underline-offset-2 hover:underline touch-target-inline" href={item.url} target="_blank" rel="noreferrer">#{item.ticket}</a> : <span>#{item.ticket}</span>}
        {item.board && <> on <Link className="text-primary underline-offset-2 hover:underline touch-target-inline" to={repoPath(repo, `/w/${encodeURIComponent(item.board)}`)}>{item.board}</Link></>}
      </p>
    )
  }
  return <p className="text-sm font-medium text-muted-foreground" data-testid="daily-item-state">{item.status === 'watch' ? 'Watching' : 'Dropped'}</p>
}

function ItemCard({ repo, dailyId, item }: { repo: string; dailyId: number; item: DailyItem }) {
  const decide = useDecideItem(repo, dailyId)
  const [picking, setPicking] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const mobile = useIsMobile()
  // A decided item cannot be changed, so a phone asks before a final one-tap action.
  const [confirming, setConfirming] = useState<'watch' | 'drop' | null>(null)
  const busy = decide.isPending
  const sending = busy ? decide.variables?.body.action : null
  const send = (body: DailyItemRequest, done?: () => void) => {
    setError(null)
    decide.mutate({ itemId: item.id, body }, { onSuccess: done, onError: (e) => setError(e.message) })
  }
  const BTN = 'max-md:h-11'
  return (
    <li className="rounded-xl border bg-card p-3" data-testid={`daily-item-${item.id}`} data-status={item.status}>
      <h4 className="text-sm font-semibold">{item.title}</h4>
      {item.body && <p className="mt-1 whitespace-pre-wrap break-words text-sm">{item.body}</p>}
      {item.why && <p className="mt-1 whitespace-pre-wrap break-words text-xs text-muted-foreground">Why: {item.why}</p>}
      <div className="mt-3">
        {item.status !== 'proposed' ? (
          <Decided repo={repo} item={item} />
        ) : (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" className={BTN} disabled={busy} onClick={() => { setError(null); setPicking(true) }}>
              <TicketPlusIcon /> Create ticket
            </Button>
            <Button size="sm" variant="outline" className={BTN} disabled={busy} onClick={() => (mobile ? setConfirming('watch') : send({ action: 'watch' }))}>
              {sending === 'watch' ? <Loader2Icon className="animate-spin" /> : <EyeIcon />} Keep as watch
            </Button>
            <Button size="sm" variant="ghost" className={BTN} disabled={busy} onClick={() => (mobile ? setConfirming('drop') : send({ action: 'drop' }))}>
              {sending === 'drop' ? <Loader2Icon className="animate-spin" /> : <Trash2Icon />} Drop
            </Button>
          </div>
        )}
        {error && !picking && <p role="alert" className="mt-2 text-sm text-destructive" data-testid="daily-item-error">{error}</p>}
      </div>
      {item.status === 'proposed' && (
        <ConfirmSheet
          open={confirming !== null}
          title={confirming === 'watch' ? 'Keep this item as a watch?' : 'Drop this item?'}
          description="It can't be changed afterwards."
          confirmLabel={confirming === 'watch' ? 'Keep as watch' : 'Drop'}
          tone={confirming === 'drop' ? 'destructive' : 'default'}
          pending={busy}
          testId="daily-item-confirm"
          confirmTestId="daily-item-confirm-yes"
          onCancel={() => { setError(null); setConfirming(null) }}
          onConfirm={() => confirming && send({ action: confirming }, () => setConfirming(null))}
        >
          {error && confirming ? <p role="alert" className="text-sm text-destructive" data-testid="daily-item-confirm-error">{error}</p> : null}
        </ConfirmSheet>
      )}
      {item.status === 'proposed' && (
        <TicketPicker
          repo={repo} item={item} open={picking} onOpenChange={setPicking} pending={busy} error={error}
          onConfirm={(board, title) => send({ action: 'ticket', board, title }, () => setPicking(false))}
        />
      )}
    </li>
  )
}

/** The action items of a daily. Undecided ones stay proposals; nothing is created until a person taps. */
export function ActionItems({ repo, dailyId, items, status }: { repo: string; dailyId: number; items: DailyItem[]; status?: DailyStatus }) {
  if (items.length === 0 && status === 'summarizing') return <p className="text-sm text-muted-foreground" data-testid="daily-items-pending">Items appear when the summary is written.</p>
  if (items.length === 0 && status === 'summary_failed') return <p className="text-sm text-muted-foreground" data-testid="daily-items-failed">No items because the summary failed. Try again from Summary.</p>
  if (items.length === 0) return <p className="text-sm text-muted-foreground" data-testid="daily-no-items">This daily proposed no action items.</p>
  return (
    <div data-testid="daily-items">
      <p className="mb-3 text-xs text-muted-foreground">Nothing is created until you confirm. Items you leave alone stay proposals.</p>
      <ul className="space-y-3">{items.map((i) => <ItemCard key={i.id} repo={repo} dailyId={dailyId} item={i} />)}</ul>
    </div>
  )
}
