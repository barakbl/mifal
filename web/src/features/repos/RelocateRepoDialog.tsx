import { useId, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { LoaderCircleIcon } from 'lucide-react'
import { toast } from 'sonner'
import { create } from 'zustand'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Button } from '@/components/ui/button'
import { api, qk } from '@/lib/api/client'
import { useRepos } from '@/lib/repo'
import { isAddable, tildify } from './lib'
import { InspectionCard, PathField, usePathInspection } from './PathField'

interface RelocateState {
  repoId: string | null
  open: (repoId: string) => void
  close: () => void
}

export const useRelocateRepoDialog = create<RelocateState>((set) => ({
  repoId: null,
  open: (repoId) => set({ repoId }),
  close: () => set({ repoId: null }),
}))

function RelocateForm({ repoId, onClose }: { repoId: string; onClose: () => void }) {
  const uid = useId()
  const qc = useQueryClient()
  const [path, setPath] = useState('')
  const [serverError, setServerError] = useState<string | null>(null)
  const state = usePathInspection(path)
  const ok = isAddable(state.inspection, repoId)

  const move = useMutation({
    mutationFn: () => api.updateRepo(repoId, { path: state.inspection!.path }),
    onSuccess: async (repo) => {
      await qc.invalidateQueries({ queryKey: qk.repos })
      await qc.invalidateQueries({ queryKey: qk.repo(repoId) })
      toast.success(`Moved ${repo.name}`, { description: tildify(repo.path) })
      onClose()
    },
    onError: (e: Error) => setServerError(e.message),
  })

  return (
    <form
      noValidate
      data-testid="relocate-form"
      className="grid grid-cols-1 gap-4"
      onSubmit={(e) => {
        e.preventDefault()
        if (!ok || move.isPending) return
        setServerError(null)
        move.mutate()
      }}
    >
      <div className="grid grid-cols-1 gap-1.5">
        <label htmlFor={`${uid}-path`} className="text-sm font-medium">New folder</label>
        <PathField id={`${uid}-path`} testId="relocate-path" value={path} autoFocus onChange={(v) => { setPath(v); setServerError(null) }} />
      </div>
      <InspectionCard path={path} state={state} selfId={repoId} onUsePath={setPath} onNavigate={onClose} />
      {serverError && (
        <p role="alert" data-testid="relocate-error" className="rounded-lg border border-status-fail/30 bg-status-fail/8 p-3 text-sm text-status-fail-text">{serverError}</p>
      )}
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="ghost" className="max-md:h-11" onClick={onClose}>Cancel</Button>
        <Button type="submit" data-testid="relocate-submit" disabled={!ok || move.isPending} className="max-md:h-11">
          {move.isPending && <LoaderCircleIcon className="animate-spin" />}
          Relocate
        </Button>
      </div>
    </form>
  )
}

/** Mount once (RootLayout); open with `useRelocateRepoDialog.getState().open(id)`. */
export function RelocateRepoDialog() {
  const { repoId, close } = useRelocateRepoDialog()
  const repo = useRepos().data?.repos.find((r) => r.id === repoId)
  return (
    <ResponsiveModal
      open={repoId !== null}
      onOpenChange={(o) => !o && close()}
      title={repo ? `Relocate ${repo.name}` : 'Relocate repo'}
      description={
        repo?.github
          ? `Pick the folder where ${repo.github} lives now. It must have the same GitHub remote.`
          : 'Pick the folder where this repo lives now.'
      }
    >
      {repoId && <RelocateForm key={repoId} repoId={repoId} onClose={close} />}
    </ResponsiveModal>
  )
}
