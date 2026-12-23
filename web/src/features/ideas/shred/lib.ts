import type { Idea } from '@/lib/api/types'

/** The one line shown with each shred. Fixed on purpose: English, playful (#1378). */
export const SHRED_LINES = [
  'Shredded. Even the bad parts.',
  'That idea is now confetti.',
  'Nom nom. Tasted like ambition.',
  'Gone, but the shredder will remember.',
  'Filed under S for spaghetti.',
  'The idea has left the building, in strips.',
  'Very secure. Very dramatic.',
  'The hamster thanks you for the bedding.',
] as const

/** One random line of the list (`rand` is a parameter so a test can pick). */
export function pickLine(rand: () => number = Math.random): string {
  return SHRED_LINES[Math.min(SHRED_LINES.length - 1, Math.floor(rand() * SHRED_LINES.length))]
}

/** A note with a ticket (In work, or any ticket number) keeps its idea: the GitHub ticket stays, so the note does not go. */
export function canShred(idea: Pick<Idea, 'maturity' | 'ticket_number' | 'ticket_numbers'>): boolean {
  return idea.maturity !== 'in_work' && idea.ticket_number == null && (idea.ticket_numbers?.length ?? 0) === 0
}

export const SHREDDER_ID = 'shredder'
const SOUND_KEY = 'mifal.ideas.shredSound'

/** The sound is on unless the person turned it off. A storage that throws counts as the default. */
export function readSoundOn(): boolean {
  try {
    return window.localStorage.getItem(SOUND_KEY) !== 'off'
  } catch {
    return true
  }
}

export function writeSoundOn(on: boolean): void {
  try {
    window.localStorage.setItem(SOUND_KEY, on ? 'on' : 'off')
  } catch {
    // storage is blocked (private mode): the choice lasts until the page is left
  }
}

export function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
}
