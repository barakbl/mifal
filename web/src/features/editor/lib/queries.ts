import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import { validateFactory, issueIndex, type Issue } from '../model/validation'
import { useEditor } from './context'

export function useAgents() {
  return useQuery({ queryKey: qk.agents, queryFn: api.listAgents, staleTime: 30_000 })
}
export function useChecks() {
  return useQuery({ queryKey: qk.checks, queryFn: api.listChecks, staleTime: 30_000 })
}

/** Live validation of the current factory (check existence verified once checks have loaded). */
export function useIssues(): { issues: Issue[]; index: ReturnType<typeof issueIndex> } {
  const factory = useEditor((s) => s.factory)
  const checks = useChecks().data
  return useMemo(() => {
    const issues = validateFactory(factory, { checks })
    return { issues, index: issueIndex(issues) }
  }, [factory, checks])
}
