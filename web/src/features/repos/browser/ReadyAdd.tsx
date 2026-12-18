import { useId, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { LoaderCircleIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api, qk } from '@/lib/api/client'
import type { FolderVerdict } from '@/lib/api/types'
import { isAddable } from '../lib'
import { useAddRepo, validateRepoId } from '../useAddRepo'

/** The "Ready to add" form of the desktop panel: the name in mifal, Explore now, and the Add button. The id comes from the folder. */
export function ReadyAdd({ verdict, folderName, onClose }: { verdict: FolderVerdict; folderName: string; onClose: () => void }) {
  const uid = useId()
  const insp = useQuery({ queryKey: qk.fsInspect(verdict.path), queryFn: () => api.inspectPath(verdict.path), staleTime: 5_000, retry: false })
  const [name, setName] = useState<string | null>(null)
  const [explore, setExplore] = useState(true)
  const addRepo = useAddRepo(onClose)
  const i = insp.data
  const nameValue = name ?? i?.suggested_name ?? folderName
  const id = i?.suggested_id ?? ''
  const addable = isAddable(i) && !validateRepoId(id)
  const problem = insp.isError ? 'Couldn’t check this folder. Open it again, or pick another one.' : i && !addable ? (i.error ?? validateRepoId(id)) : null

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!addable || addRepo.pending) return
    addRepo.add({ path: i!.path, id, name: nameValue, explore })
  }

  return (
    <form onSubmit={submit} noValidate className="grid grid-cols-1 gap-3" data-testid="ready-add">
      <div className="grid grid-cols-1 gap-1.5">
        <label htmlFor={`${uid}-name`} className="text-sm font-medium">Name in mifal</label>
        <Input
          id={`${uid}-name`}
          data-testid="add-repo-name"
          value={nameValue}
          autoComplete="off"
          onChange={(e) => setName(e.target.value)}
          className="h-9 text-sm"
        />
      </div>
      <label className="flex cursor-pointer items-start gap-3 text-sm has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/40 pointer-coarse:min-h-11">
        <input type="checkbox" data-testid="add-repo-explore" checked={explore} onChange={(e) => setExplore(e.target.checked)} className="mt-0.5 size-4 shrink-0 accent-[var(--brand)]" />
        <span className="min-w-0">
          <span className="font-medium">Explore now</span>
          <span className="mt-0.5 block text-xs leading-relaxed text-muted-foreground">Runs the explorer agent (real Claude run, ~$0.30) to detect test/lint commands and write context</span>
        </span>
      </label>
      {(addRepo.error || problem) && (
        <p role="alert" data-testid="add-repo-error" className="rounded-lg border border-status-fail/30 bg-status-fail/8 p-3 text-sm text-status-fail-text">{addRepo.error ?? problem}</p>
      )}
      <div>
        <Button type="submit" data-testid="choose-folder" disabled={!addable || addRepo.pending}>
          {addRepo.pending && <LoaderCircleIcon className="animate-spin" />}
          Add {nameValue.trim() || folderName}
        </Button>
      </div>
    </form>
  )
}
