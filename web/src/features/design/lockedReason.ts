/** Why a design cannot be changed right now, in the words a disabled control shows on tap. `null` when it can. */
export function lockedReason(s: {
  parked: boolean; isLatest: boolean; building: unknown; archived?: boolean | null; needsPick: boolean; reviewRunning?: boolean
}): string | null {
  if (s.archived) return 'This design is archived.'
  if (s.needsPick) return 'Pick an option first.'
  if (s.building) return 'A build is running. Wait for it to finish.'
  if (s.reviewRunning) return 'A review is running. Wait for it to finish.'
  if (!s.isLatest) return 'Only the latest version can be changed. Switch to it.'
  if (!s.parked) return 'The ticket is not parked, so the design is read-only.'
  return null
}
