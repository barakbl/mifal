import { useCallback, useEffect, useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'

/** How long a folder may load before "Taking longer than usual" shows. */
export const SLOW_LOAD_MS = 4000

/** State of the folder browser: the folder being looked at, hidden folders on/off, the listing and its verdict. */
export function useFolderBrowser(initialPath = '', slowMs = SLOW_LOAD_MS) {
  const [path, setPath] = useState(initialPath)
  const [showHidden, setShowHidden] = useState(false)
  const [slow, setSlow] = useState(false)

  const listing = useQuery({
    queryKey: qk.fsBrowse(path, showHidden),
    queryFn: () => api.browseFolder(path, showHidden),
    placeholderData: keepPreviousData,
    staleTime: 2_000,
    retry: false,
  })
  // the listing is for the requested folder only when its path matches; until then the old one is just a placeholder
  const loading = listing.isFetching && (listing.isPlaceholderData || !listing.data)
  const current = listing.isError ? null : listing.data?.path ?? null

  const verdict = useQuery({
    queryKey: qk.fsVerdict(current ?? ''),
    queryFn: () => api.folderVerdict(current!),
    enabled: current !== null && !listing.isPlaceholderData,
    staleTime: 2_000,
    retry: false,
  })

  useEffect(() => {
    setSlow(false)
    if (!loading) return
    const t = window.setTimeout(() => setSlow(true), slowMs)
    return () => window.clearTimeout(t)
  }, [loading, path, showHidden, slowMs])

  const go = useCallback((p: string) => setPath(p), [])
  const retry = useCallback(() => { void listing.refetch() }, [listing])

  return {
    path, go, showHidden, setShowHidden,
    listing: listing.isPlaceholderData ? undefined : listing.data,
    stale: listing.isPlaceholderData ? listing.data : undefined,
    loading, slow, error: listing.isError && !listing.isFetching ? listing.error : null, retry,
    verdict: verdict.data, verdictLoading: verdict.isFetching, verdictError: verdict.isError,
    refresh: () => { void listing.refetch(); void verdict.refetch() },
  }
}
