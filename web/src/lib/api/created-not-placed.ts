import type { CreatedNotPlacedBody } from './types'
import { HttpError } from './client'

/** The ticket exists on GitHub, but placing it failed: what the dialog shows instead of a way to create it again. */
export interface CreatedNotPlaced { number: number; url: string; board: string | null; stage: 'assign' | 'start'; message: string }

/** The answer of a create that made the issue but could not place or start it (`reason: created_not_placed`), or null. */
export function createdNotPlacedOf(e: unknown): CreatedNotPlaced | null {
  if (!(e instanceof HttpError)) return null
  const b = e.body as Partial<CreatedNotPlacedBody> | undefined
  if (!b || b.reason !== 'created_not_placed' || typeof b.number !== 'number') return null
  return { number: b.number, url: b.url ?? '', board: b.board ?? null, stage: b.stage === 'start' ? 'start' : 'assign', message: b.detail ?? e.message }
}

