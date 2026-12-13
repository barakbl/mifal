import { LoaderCircleIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import type { CreatedNotPlaced } from '@/lib/api/created-not-placed'

export type { CreatedNotPlaced }

export function CreatedNotPlacedAlert({ placed, triageTo, onLeave, onRetry, retrying, retryError }: {
  placed: CreatedNotPlaced
  triageTo: string
  onLeave: () => void
  onRetry: () => void
  retrying: boolean
  retryError: string | null
}) {
  const link = 'text-sm font-medium underline underline-offset-4 touch-target-inline'
  return (
    <div
      role="alert"
      data-testid="ticket-created-not-placed"
      className="mb-4 flex flex-col gap-2 rounded-md border border-status-fail/40 bg-status-fail/5 p-3 text-sm text-status-fail-text"
    >
      <p className="break-words font-medium">
        Created #{placed.number}, but couldn&apos;t assign it{placed.board ? ` to ${placed.board}` : ''}.
      </p>
      <p className="break-words">{placed.message} It exists already: do not create it again.</p>
      {retryError && <p className="break-words">{retryError}</p>}
      <div className="flex flex-wrap items-center gap-3">
        {placed.url && (
          <a href={placed.url} target="_blank" rel="noreferrer" data-testid="created-open" className={link}>
            Open #{placed.number}
          </a>
        )}
        <Link to={triageTo} onClick={onLeave} data-testid="created-triage" className={link}>
          Triage it
        </Link>
        {placed.board && placed.stage === 'assign' && (
          <Button type="button" size="sm" variant="outline" onClick={onRetry} disabled={retrying} data-testid="created-retry">
            {retrying && <LoaderCircleIcon className="animate-spin" />}
            Retry assign
          </Button>
        )}
      </div>
    </div>
  )
}
