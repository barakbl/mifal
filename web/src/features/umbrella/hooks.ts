import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import type { UmbrellaResult } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

const POLL_MS = 15_000

/** The result of an autonomous umbrella in every phase. It refetches on `board` events and every 15 s until the umbrella is done. */
export function useUmbrellaResult(n: number, enabled = true) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.umbrellaResult(repo, n),
    queryFn: () => api.getUmbrellaResult(repo, n),
    enabled,
    refetchInterval: (q) => (q.state.data?.phase === 'done' ? false : POLL_MS),
    retry: false,
  })
}

export function useUmbrellaLog(n: number, enabled = true) {
  const repo = useRepoId()
  return useQuery({
    queryKey: qk.umbrellaLog(repo, n),
    queryFn: () => api.getUmbrellaLog(repo, n),
    enabled,
    refetchInterval: POLL_MS,
    retry: false,
  })
}

/** The owner's routes. Each answers the new result, which is put in the cache at once. */
export function useUmbrellaActions(n: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  const put = (r: UmbrellaResult) => {
    qc.setQueryData(qk.umbrellaResult(repo, n), r)
    void qc.invalidateQueries({ queryKey: ['repo', repo, 'umbrella'] })
  }
  return {
    fix: useMutation({ mutationFn: (v: { rows: string[]; words: string }) => api.fixUmbrella(repo, n, v.rows, v.words), onSuccess: put }),
    drop: useMutation({ mutationFn: (promise: string) => api.dropPromise(repo, n, promise), onSuccess: put }),
    approve: useMutation({ mutationFn: () => api.approveUmbrella(repo, n), onSuccess: put }),
    limit: useMutation({
      mutationFn: (usd: number) => api.raiseUmbrellaLimit(repo, n, usd),
      onSuccess: () => void qc.invalidateQueries({ queryKey: ['repo', repo, 'umbrella'] }),
    }),
  }
}
