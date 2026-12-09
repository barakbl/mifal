import { LoaderCircleIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { HttpError } from '@/lib/api/client'
import type { CreatedNotPlacedBody } from '@/lib/api/types'

/** The ticket exists on GitHub, but placing it failed: what the dialog shows instead of a way to create it again. */
export interface CreatedNotPlaced { number: number; url: string; board: string | null; message: string }

/** The answer of a create that made the issue but could not place or start it (`reason: created_not_placed`), or null. */
export function createdNotPlacedOf(e: unknown): CreatedNotPlaced | null {
  if (!(e instanceof HttpError)) return null
  const b = e.body as Partial<CreatedNotPlacedBody> | undefined
  if (!b || b.reason !== 'created_not_placed' || typeof b.number !== 'number') return null
  return { number: b.number, url: b.url ?? '', board: b.board ?? null, message: b.detail ?? e.message }
}

export function CreatedNotPlacedAlert({ placed, triageTo, onLeave, onRetry, retrying, retryError }: {
  placed: CreatedNotPlaced
  triageTo: string
  onLeave: () => void
  onRetry: () => void
  retrying: boolean
  retryError: string | null
}) {
  const link = 'text-sm font-medium underline underline-offset-4'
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
        {placed.board && (
          <Button type="button" size="sm" variant="outline" onClick={onRetry} disabled={retrying} data-testid="created-retry">
            {retrying && <LoaderCircleIcon className="animate-spin" />}
            Retry assign
          </Button>
        )}
      </div>
    </div>
  )
}
