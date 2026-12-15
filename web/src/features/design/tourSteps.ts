// The first-run tour of the studio: four steps, each pointing at a part of the page by its `data-tour` attribute.
export interface TourStep { id: string; title: string; text: string }

export const TOUR: TourStep[] = [
  { id: 'steps', title: 'Steps at the top', text: 'Where you are, what is done and what is missing. Click a done step to look back at it.' },
  { id: 'missing', title: 'What is missing', text: 'Always here. Each item links to where you fix it. Finish is never greyed out.' },
  { id: 'next', title: 'The one next action', text: 'Every step tells you the single thing to do next.' },
  { id: 'chat', title: 'Chat on the demo', text: 'It knows the screen and element you inspect, and can turn an answer into a change.' },
]

export const TOUR_KEY = 'mifal.design.tour'
export const TOUR_SKIPPED_TOAST = 'Tour skipped. Replay it any time from Tour at the top.'

/** Whether the tour was finished or skipped before. Storage that is blocked counts as seen: a highlight that never goes away is worse. */
export function tourSeen(): boolean {
  try { return window.localStorage.getItem(TOUR_KEY) !== null } catch { return true }
}

export function markTourSeen(how: 'done' | 'skipped'): void {
  try { window.localStorage.setItem(TOUR_KEY, how) } catch { /* storage blocked: the tour just runs again next time */ }
}
