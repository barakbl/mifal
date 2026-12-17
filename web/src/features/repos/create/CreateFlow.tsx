import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, HttpError, qk } from '@/lib/api/client'
import type { RepoJobKind } from '@/lib/api/types'
import { NewRepoForm, type RepoDraft } from './NewRepoForm'
import { ReviewStep } from './ReviewStep'
import { scrubHome } from './lib'

export function startErrorText(e: unknown): string {
  if (e instanceof HttpError && e.status < 500) return scrubHome(e.message)
  return 'mifal couldn’t start the job. Try again, or use the command below the form.'
}

export interface CreateFlowProps {
  kind: RepoJobKind
  path: string
  display: string
  onBack: () => void
  /** the job was started; its progress is next */
  onStarted: () => void
}

/** New repo form, then (for a folder with files) the review and secret guard, then the job. */
export function CreateFlow({ kind, path, display, onBack, onStarted }: CreateFlowProps) {
  const qc = useQueryClient()
  const [draft, setDraft] = useState<RepoDraft | null>(null)
  const [reviewing, setReviewing] = useState(false)
  const start = useMutation({
    mutationFn: (d: RepoDraft) =>
      api.startRepoJob({ kind, path, name: d.name, owner: d.owner, visibility: d.visibility, description: d.description, starter: d.starter, clone: null, into_new_folder: false }),
    onSuccess: async (job) => {
      qc.setQueryData(qk.repoJob(path), job)
      // the server remembers owner and visibility for the next time (R45)
      await qc.invalidateQueries({ queryKey: qk.globalSettings })
      onStarted()
    },
  })

  if (reviewing && draft) {
    return (
      <ReviewStep
        path={path}
        draft={draft}
        onBack={() => { setReviewing(false); start.reset() }}
        onPush={() => start.mutate(draft)}
        starting={start.isPending}
        error={start.isError ? startErrorText(start.error) : null}
      />
    )
  }
  return (
    <NewRepoForm
      kind={kind}
      display={display}
      onBack={onBack}
      starting={start.isPending}
      error={start.isError ? startErrorText(start.error) : null}
      onNext={(d) => {
        setDraft(d)
        if (kind === 'files') setReviewing(true)
        else start.mutate(d)
      }}
    />
  )
}
