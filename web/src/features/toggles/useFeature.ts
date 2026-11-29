import { useQuery } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'

/** One query shared by every caller of `useFeature` and the nav dot. The server publishes a `features` event when a
 *  toggle changes (lib/api/events.ts), which invalidates it. */
export function useFeatures() {
  return useQuery({ queryKey: qk.features(), queryFn: () => api.getFeatures(), staleTime: 30_000, retry: false })
}

/** mifal's own feature toggle `name` (server/src/mifal/features.py): `null` while loading, `false` when it is off, an
 *  unknown name, or the toggles cannot be read. The old path is the default, so treat `null` like `false`. */
export function useFeature(name: string): boolean | null {
  const q = useFeatures()
  if (q.isPending) return null
  return q.data?.toggles.find((t) => t.name === name)?.state === 'on'
}

/** Declared toggles created since the Toggles page was last opened (0 while unknown). */
export function useNewFeatureCount(): number {
  return useFeatures().data?.new.length ?? 0
}
