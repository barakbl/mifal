import { createContext } from 'react'
import type { Health } from './health'

/** How a box is drawn on top of its note: dimmed (a filter or a search leaves it out), a search hit, the one flown to. */
export interface NoteDecor {
  dim: boolean; hit: boolean; active: boolean; health: Health
  /** in focus mode: the focused note, or one in reach of it */
  focus?: 'self' | 'near'
}
export const MapDecor = createContext<ReadonlyMap<string, NoteDecor>>(new Map())
