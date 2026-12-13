import { useId, useState } from 'react'
import { useAutoFocus } from '@/hooks/use-mobile'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { LoaderCircleIcon } from 'lucide-react'
import { toast } from 'sonner'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api, qk } from '@/lib/api/client'
import type { RepoSummary, UpdateRepoRequest } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { validateRepoId } from './AddRepoDialog'

function RenameForm({ repo, onClose }: { repo: RepoSummary; onClose: () => void }) {
  const autoFocusOk = useAutoFocus()
  const uid = useId()
  const qc = useQueryClient()
  const [name, setName] = useState(repo.name)
  const [id, setId] = useState(repo.id)
  const [serverError, setServerError] = useState<string | null>(null)
  const idError = validateRepoId(id)
  const changed = name.trim() !== repo.name || id !== repo.id
  const valid = !idError && name.trim() !== ''

  const save = useMutation({
    mutationFn: () => {
      const body: UpdateRepoRequest = {}
      if (name.trim() !== repo.name) body.name = name.trim()
      if (id !== repo.id) body.id = id
      return api.updateRepo(repo.id, body)
    },
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: qk.repos })
      toast.success('Repo updated')
      onClose()
    },
    onError: (e: Error) => setServerError(e.message),
  })

  return (
    <form
      noValidate
      className="grid grid-cols-1 gap-4"
      data-testid="rename-form"
      onSubmit={(e) => { e.preventDefault(); if (changed && valid && !save.isPending) { setServerError(null); save.mutate() } }}
    >
      <div className="grid grid-cols-1 gap-1.5">
        <label htmlFor={`${uid}-name`} className="text-sm font-medium">Name</label>
        <Input id={`${uid}-name`} data-testid="rename-name" autoFocus={autoFocusOk} value={name} autoComplete="off" onChange={(e) => setName(e.target.value)} className="h-10 text-[15px] md:h-9 md:text-sm" />
      </div>
      <div className="grid grid-cols-1 gap-1.5">
        <label htmlFor={`${uid}-id`} className="text-sm font-medium">Id</label>
        <Input
          id={`${uid}-id`}
          data-testid="rename-id"
          value={id}
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          aria-invalid={!!idError || undefined}
          aria-describedby={`${uid}-id-hint`}
          onChange={(e) => setId(e.target.value.trim().toLowerCase())}
          className="h-10 font-mono text-[15px] md:h-9 md:text-[13px]"
        />
        <p id={`${uid}-id-hint`} role={idError ? 'alert' : undefined} className={cn('text-xs', idError ? 'text-destructive' : 'text-muted-foreground')}>
          {idError ?? 'Changing the id changes the repo’s URL.'}
        </p>
      </div>
      {serverError && <p role="alert" className="rounded-lg border border-status-fail/30 bg-status-fail/8 p-3 text-sm text-status-fail-text">{serverError}</p>}
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="ghost" className="max-md:h-11" onClick={onClose}>Cancel</Button>
        <Button type="submit" data-testid="rename-submit" disabled={!changed || !valid || save.isPending} className="max-md:h-11">
          {save.isPending && <LoaderCircleIcon className="animate-spin" />}
          Save
        </Button>
      </div>
    </form>
  )
}

export function RenameRepoDialog({ repo, onClose }: { repo: RepoSummary | null; onClose: () => void }) {
  return (
    <ResponsiveModal open={repo !== null} onOpenChange={(o) => !o && onClose()} title="Rename repo" description="The name is for display; the id is used in URLs.">
      {repo && <RenameForm key={repo.id} repo={repo} onClose={onClose} />}
    </ResponsiveModal>
  )
}
