import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import { useRepoId } from '@/lib/repo'
import { validateGraph, issueIndex, type Issue } from '../model/validation'
import { useEditor } from './context'

export function useAgents() {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.agents(repo), queryFn: () => api.listAgents(repo), staleTime: 30_000 })
}
export function useChecks() {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.checks(repo), queryFn: () => api.listChecks(repo), staleTime: 30_000 })
}

/** Live validation of the current graph (check existence verified once checks have loaded). */
export function useIssues(): { issues: Issue[]; index: ReturnType<typeof issueIndex> } {
  const graph = useEditor((s) => s.graph)
  const checks = useChecks().data
  return useMemo(() => {
    const issues = validateGraph(graph, { checks })
    return { issues, index: issueIndex(issues) }
  }, [graph, checks])
}

/** Global workflow types (icon + color), shared with the rest of the app. */
export function useWorkflowTypes() {
  return useQuery({ queryKey: qk.workflowTypes, queryFn: () => api.listWorkflowTypes(), staleTime: 60_000 })
}
export function useWorkflowType(id: string | null | undefined) {
  const types = useWorkflowTypes().data
  return types?.find((t) => t.id === id) ?? null
}
