// Answering an assumption of the designer (#1414): right, corrected (the correction becomes an approved change) or taken back.
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'
import { api } from '@/lib/api/client'
import type { AssumptionAnswer } from '@/lib/api/types'
import { useRepoId } from '@/lib/repo'

export function useAnswerAssumption(number: number, option: string) {
  const repo = useRepoId()
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: AssumptionAnswer }) => api.answerAssumption(repo, number, option, id, body),
    // the option (its assumptions), its changes list (a correction adds one) and the finish gate all show the answer
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['repo', repo, 'design', number, 'option', option] }),
    onError: (e) => toast.error('Could not save the answer', { description: e instanceof Error ? e.message : 'The server refused it' }),
  })
}
