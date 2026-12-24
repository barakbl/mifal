import { useFeature, useFeatures } from '@/features/toggles/useFeature'

/** The Lab's feature toggle (server/src/mifal/lab.py). Kept free of page imports: the menu loads it. */
export const LAB_TOGGLE = 'mifal-1384-lab'

/** `true` when the Lab is on, `false` when it is off or cannot be read, `null` while the toggles load. */
export function useLabOn(): boolean | null {
  return useFeature(LAB_TOGGLE)
}

export type LabToggle = { state: 'loading' | 'on' | 'off' } | { state: 'error'; error: Error; retry: () => void; retrying: boolean }

/** The toggle as the page needs it: unlike `useLabOn`, "the toggles could not be read" is told apart from "off", so the page never
 *  says the Lab is turned off when it does not know. */
export function useLabToggle(): LabToggle {
  const q = useFeatures()
  // A failed refetch with an answer already cached keeps that answer (as `useFeature` does): the page stays as it is.
  if (q.data) return { state: q.data.toggles.find((t) => t.name === LAB_TOGGLE)?.state === 'on' ? 'on' : 'off' }
  if (q.isError) return { state: 'error', error: q.error, retry: () => void q.refetch(), retrying: q.isFetching }
  return { state: 'loading' }
}
