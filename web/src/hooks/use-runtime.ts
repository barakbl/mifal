import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api, qk } from '@/lib/api/client'
import { createdNotPlacedOf } from '@/lib/api/created-not-placed'
import type { CreatedIssue, CreatedIssues, CreateIssueRequest, CreateIssuesRequest, DraftChatRequest, GrillFinishRequest, GrillQuestionsRequest, GrillResearchRequest, RuntimeStatus, SuggestBoardRequest, UpdateIssueRequest, WorkflowChatRequest } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

/** Runtime status, kept fresh by SSE `runtime` events (and a slow poll as a fallback). */
export function useRuntime() {
  const repo = useRepoId()
  return useQuery({ queryKey: qk.runtime(repo), queryFn: () => api.getRuntime(repo), refetchInterval: 30_000 })
}

/** "Sync now": runs a GitHub sync and refreshes the board. */
export function useSyncNow() {
  const qc = useQueryClient()
  const repo = useRepoId()
  return useMutation({
    mutationFn: () => api.sync(repo),
    onSuccess: (status: RuntimeStatus) => {
      qc.setQueryData(qk.runtime(repo), status)
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] }) // every workflow's board
      if (status.sync_error) toast.error('Sync finished with an error', { description: status.sync_error })
      else toast.success('Synced with GitHub')
    },
    onError: (e: Error) => toast.error('Sync failed', { description: e.message }),
  })
}

/** "New ticket": opens the GitHub issue (optionally starting it) and refreshes every board. */
/** `inlineNotPlaced`: the caller shows a created-but-not-placed answer itself, so no warning toast. */
export function useCreateIssue(opts?: { inlineNotPlaced?: boolean }) {
  const qc = useQueryClient()
  const repo = useRepoId()
  return useMutation({
    mutationFn: (body: CreateIssueRequest) => api.createIssue(repo, body),
    onSuccess: (issue: CreatedIssue) => {
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] }) // every workflow's board
      void qc.invalidateQueries({ queryKey: ['triage'] }) // an untriaged ticket is on the Triage page
      toast.success(
        issue.started ? `Ticket #${issue.number} created and started`
          : issue.workflow ? `Ticket #${issue.number} saved to the ${issue.workflow} backlog`
            : `Ticket #${issue.number} saved, waiting for triage`,
      )
    },
    onError: (e: Error) => {
      const placed = createdNotPlacedOf(e)
      if (!placed) return toast.error('Could not create the ticket', { description: e.message })
      // the ticket exists: say so and refresh the lists it is (or will be) on
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] })
      void qc.invalidateQueries({ queryKey: ['triage'] })
      if (opts?.inlineNotPlaced) return
      toast.warning(`Ticket #${placed.number} created, but couldn't assign it`, { description: e.message })
    },
  })
}

/** The form's board step: Haiku's board for the text of a ticket that is not created yet (suggestion null: unsure). */
export function useSuggestBoard() {
  const repo = useRepoId()
  return useMutation({ mutationFn: (body: SuggestBoardRequest) => api.suggestBoard(repo, body) })
}

/** "Create task" with several tabs: opens every task, links them and makes the umbrella. Partial results are shown by the dialog. */
export function useCreateIssues() {
  const qc = useQueryClient()
  const repo = useRepoId()
  return useMutation({
    mutationFn: (body: CreateIssuesRequest) => api.createIssues(repo, body),
    onSuccess: (res: CreatedIssues) => {
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] })
      void qc.invalidateQueries({ queryKey: ['triage'] })
      const made = res.items.filter((i) => i.number !== null).length
      for (const i of res.items) if (i.warning) toast.warning(i.warning)
      if (res.umbrella_error) toast.error('The umbrella issue was not created', { description: res.umbrella_error })
      if (made > 0) toast.success(`${made} ${made === 1 ? 'task' : 'tasks'} created${res.umbrella ? `, umbrella #${res.umbrella.number}` : ''}`)
    },
    onError: (e: Error) => toast.error('Could not create the tasks', { description: e.message }),
  })
}

/** "Edit ticket": rewrites an existing issue's title and body in place and refreshes its sheet and the boards. */
export function useUpdateIssue() {
  const qc = useQueryClient()
  const repo = useRepoId()
  return useMutation({
    mutationFn: ({ number, ...body }: UpdateIssueRequest & { number: number }) => api.updateIssue(repo, number, body),
    onSuccess: (_res, vars) => {
      void qc.invalidateQueries({ queryKey: qk.issue(repo, vars.number) })
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] })
      toast.success(`Ticket #${vars.number} updated`)
    },
    onError: (e: Error) => toast.error('Could not update the ticket', { description: e.message }),
  })
}

/** Chat with the planner about a ticket draft (stateless: the dialog sends the draft and the history). */
export function useDraftChat() {
  const repo = useRepoId()
  return useMutation({ mutationFn: (body: DraftChatRequest) => api.draftChat(repo, body) })
}

/** Chat with the planner about the workflow being edited (stateless: the editor sends the graph and the history). */
export function useWorkflowChat(id: string) {
  const repo = useRepoId()
  return useMutation({ mutationFn: (body: WorkflowChatRequest) => api.workflowChat(repo, id, body) })
}

/** "Grill me": the questions for a ticket draft or workflow, one deep research (costly), and the final summary. */
export function useGrillQuestions() {
  const repo = useRepoId()
  return useMutation({ mutationFn: (body: GrillQuestionsRequest) => api.grillQuestions(repo, body) })
}
export function useGrillResearch() {
  const repo = useRepoId()
  return useMutation({ mutationFn: (body: GrillResearchRequest) => api.grillResearch(repo, body) })
}
export function useGrillFinish() {
  const repo = useRepoId()
  return useMutation({ mutationFn: (body: GrillFinishRequest) => api.grillFinish(repo, body) })
}

/** Pause / resume the runtime (pausing stops new runs from starting). */
export function usePauseResume() {
  const qc = useQueryClient()
  const repo = useRepoId()
  return useMutation({
    mutationFn: (pause: boolean) => (pause ? api.pauseRuntime(repo) : api.resumeRuntime(repo)),
    onSuccess: (status: RuntimeStatus, pause) => {
      qc.setQueryData(qk.runtime(repo), status)
      void qc.invalidateQueries({ queryKey: ['repo', repo, 'workflow'] }) // every workflow's board
      toast.success(pause ? 'Runtime paused' : 'Runtime resumed')
    },
    onError: (e: Error) => toast.error('Could not change the runtime', { description: e.message }),
  })
}
