import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, HttpError, qk } from '@/lib/api/client'
import type { ApproveNetRequest, NetLoopState, NetView, StartNetRequest, SurfaceMap } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

/** The nets of the repo (a running one blocks a new one: R3). */
export function useNets() {
  const repo = useRepoId()
  return useQuery<NetView[]>({ queryKey: qk.nets(repo), queryFn: () => api.listNets(repo) })
}

/** One net; polled while it is surveying. */
export function useNet(issue: number) {
  const repo = useRepoId()
  return useQuery<NetView>({
    queryKey: qk.net(repo, issue),
    queryFn: () => api.getNet(repo, issue),
    enabled: Number.isInteger(issue) && issue > 0,
    refetchInterval: (q) => (q.state.data?.state === 'surveying' ? 3_000 : false),
    retry: (count, err) => !(err instanceof HttpError && err.status < 500) && count < 1,
  })
}

/** The issue number of a 409 `net_running` answer, or null. */
export function runningIssue(err: unknown): number | null {
  if (!(err instanceof HttpError) || err.status !== 409) return null
  const n = (err.body as { issue?: unknown } | undefined)?.issue
  return typeof n === 'number' ? n : null
}

export function useStartNet(onStarted: (net: NetView) => void) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: StartNetRequest) => api.startNet(repo, body),
    onSuccess: (net) => {
      qc.setQueryData(qk.net(repo, net.issue), net)
      void qc.invalidateQueries({ queryKey: qk.nets(repo) })
      onStarted(net)
    },
    onError: (e) => {
      if (runningIssue(e) != null) void qc.invalidateQueries({ queryKey: qk.nets(repo) })
    },
  })
}

export function useRetrySurvey(issue: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.retryNetSurvey(repo, issue),
    onSuccess: (net) => qc.setQueryData(qk.net(repo, issue), net),
    onError: (e) => toast.error('Could not retry the survey', { description: e instanceof Error ? e.message : undefined }),
  })
}

export function useApproveNet(issue: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: ApproveNetRequest) => api.approveNet(repo, issue, body),
    onSuccess: (net) => {
      qc.setQueryData(qk.net(repo, issue), net)
      void qc.invalidateQueries({ queryKey: qk.nets(repo) })
      toast.success(net.harness_issue ? `Approved: harness ticket #${net.harness_issue} opened` : 'Approved: the existing harness is reused')
    },
    onError: (e) => toast.error('Could not approve the survey', { description: e instanceof Error ? e.message : undefined }),
  })
}

export function useCloseNet(issue: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.closeNet(repo, issue),
    onSuccess: (net) => {
      qc.setQueryData(qk.net(repo, issue), net)
      void qc.invalidateQueries({ queryKey: qk.nets(repo) })
      toast.success('Safety net closed')
    },
    onError: (e) => toast.error('Could not close the net', { description: e instanceof Error ? e.message : undefined }),
  })
}

const LIVE = ['building_harness', 'running', 'paused']

export function usePauseNet(issue: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.pauseNetLoop(repo, issue),
    onSuccess: (state) => qc.setQueryData(qk.netLoop(repo, issue), state),
    onError: (e) => toast.error('Could not pause the net', { description: e instanceof Error ? e.message : undefined }),
  })
}

export function useResumeNet(issue: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.resumeNetLoop(repo, issue),
    onSuccess: (state) => qc.setQueryData(qk.netLoop(repo, issue), state),
    onError: (e) => toast.error('Could not go on', { description: e instanceof Error ? e.message : undefined }),
  })
}

/** "Check new routes in": the folders the Safety net check judges new routes in. */
export function useNetSettings(issue: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (check_folders: string[]) => api.setNetSettings(repo, issue, { check_folders }),
    onSuccess: (net) => {
      qc.setQueryData(qk.net(repo, issue), net)
      void qc.invalidateQueries({ queryKey: qk.nets(repo) })
      toast.success(net.check_folders.length ? `New routes are checked in ${net.check_folders.join(', ')}` : 'New routes are checked everywhere')
    },
    onError: (e) => toast.error('Could not save the folders', { description: e instanceof Error ? e.message : undefined }),
  })
}

/** The gauge loop of a net; polled while it is live, quiet once it has stopped. */
export function useNetLoop(issue: number, enabled = true, closed = false) {
  const repo = useRepoId()
  return useQuery<NetLoopState>({
    queryKey: qk.netLoop(repo, issue),
    queryFn: () => api.getNetLoop(repo, issue),
    enabled: enabled && Number.isInteger(issue) && issue > 0,
    refetchInterval: (q) => (closed || (q.state.data && !LIVE.includes(q.state.data.stop.state)) ? false : 5_000),
    retry: (count, err) => !(err instanceof HttpError && err.status < 500) && count < 1,
  })
}

export function useNetSurface(issue: number) {
  const repo = useRepoId()
  return useQuery<SurfaceMap>({
    queryKey: qk.netSurface(repo, issue),
    queryFn: () => api.getNetSurface(repo, issue),
    enabled: Number.isInteger(issue) && issue > 0,
    retry: (count, err) => !(err instanceof HttpError && err.status < 500) && count < 1,
  })
}

/** The final report's action: adds the Safety net check to the dev workflow. */
export function useAddNetCheck(issue: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => api.addNetCheck(repo, issue),
    onSuccess: (state) => {
      qc.setQueryData(qk.netLoop(repo, issue), state)
      toast.success('Safety net check added to the dev workflow')
    },
    onError: (e) => toast.error('Could not add the check', { description: e instanceof Error ? e.message : undefined }),
  })
}

export function useFileBugTicket(issue: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => api.fileNetBugTicket(repo, issue, id),
    onSuccess: (state, id) => {
      qc.setQueryData(qk.netLoop(repo, issue), state)
      const n = state.bugs.find((b) => b.id === id)?.ticket
      toast.success(n ? `Ticket #${n} filed` : 'Ticket filed')
    },
    onError: (e) => toast.error('Could not file the ticket', { description: e instanceof Error ? e.message : undefined }),
  })
}

export function useDecideDeadCode(issue: number) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (v: { id: string; action: 'confirm' | 'reject' }) => api.decideNetDeadCode(repo, issue, v.id, v.action),
    onSuccess: (state, v) => {
      qc.setQueryData(qk.netLoop(repo, issue), state)
      toast.success(v.action === 'confirm' ? 'Dead code confirmed' : 'Reopened as a gap')
    },
    onError: (e) => toast.error('Could not save the decision', { description: e instanceof Error ? e.message : undefined }),
  })
}
