import { useEffect, useId, useState } from 'react'
import { useAutoFocus } from '@/hooks/use-mobile'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { FolderSearchIcon, LoaderCircleIcon } from 'lucide-react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { create } from 'zustand'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api, HttpError, qk } from '@/lib/api/client'
import { REPO_ID_RE } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { FolderBrowser } from './browser/FolderBrowser'
import { isAddable } from './lib'
import { InspectionCard, PathField, usePathInspection } from './PathField'

interface AddRepoDialogState {
  isOpen: boolean
  open: () => void
  close: () => void
}

export const useAddRepoDialog = create<AddRepoDialogState>((set) => ({
  isOpen: false,
  open: () => set({ isOpen: true }),
  close: () => set({ isOpen: false }),
}))

export function validateRepoId(id: string): string | null {
  if (!id) return 'Enter an id.'
  if (id.length > 40) return 'At most 40 characters.'
  if (!REPO_ID_RE.test(id)) return 'Lowercase letters, numbers and dashes; start with a letter or number.'
  return null
}

function AddRepoForm({ onClose, browsing, setBrowsing }: { onClose: () => void; browsing: boolean; setBrowsing: (b: boolean) => void }) {
  const autoFocusOk = useAutoFocus()
  const uid = useId()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [path, setPath] = useState('')
  const [id, setId] = useState<string | null>(null) // null = follow the suggestion
  const [name, setName] = useState<string | null>(null)
  const [explore, setExplore] = useState(true)
  const [serverError, setServerError] = useState<string | null>(null)

  const state = usePathInspection(path)
  const insp = state.inspection
  const idValue = id ?? insp?.suggested_id ?? ''
  const nameValue = name ?? insp?.suggested_name ?? ''
  const idError = id !== null || idValue ? validateRepoId(idValue) : null
  const addable = isAddable(insp) && !validateRepoId(idValue)

  const add = useMutation({
    mutationFn: () => api.addRepo({ path: insp!.path, id: idValue, name: nameValue.trim() || null, explore }),
    onSuccess: async (res) => {
      await qc.invalidateQueries({ queryKey: qk.repos })
      toast.success(`Added ${res.repo.name}`, {
        description: [res.explore_run ? 'The explorer is running.' : null, ...res.notes].filter(Boolean).join(' ') || undefined,
      })
      onClose()
      navigate(repoPath(res.repo.id))
    },
    onError: (e: Error) => setServerError(e instanceof HttpError && e.status >= 500 ? `Server error: ${e.message}` : e.message),
  })

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!addable || add.isPending) return
    setServerError(null)
    add.mutate()
  }

  if (browsing) {
    return (
      <FolderBrowser
        initialPath={path.trim()}
        onBack={() => setBrowsing(false)}
        onNavigate={onClose}
        onChoose={(display) => { setPath(display); setServerError(null); setBrowsing(false) }}
      />
    )
  }

  const label = 'text-sm font-medium'
  return (
    <form onSubmit={submit} noValidate className="grid grid-cols-1 gap-4" data-testid="add-repo-form">
      <div className="grid grid-cols-1 gap-1.5">
        <label htmlFor={`${uid}-path`} className={label}>Folder</label>
        <div className="flex items-start gap-2">
          <div className="min-w-0 flex-1">
            <PathField
              id={`${uid}-path`}
              testId="add-repo-path"
              value={path}
              autoFocus={autoFocusOk}
              onChange={(v) => { setPath(v); setServerError(null) }}
            />
          </div>
          <Button type="button" variant="outline" data-testid="add-repo-browse" onClick={() => setBrowsing(true)} className="h-10 shrink-0 md:h-9 pointer-coarse:h-11">
            <FolderSearchIcon aria-hidden />Browse…
          </Button>
        </div>
      </div>

      <InspectionCard path={path} state={state} onUsePath={setPath} onNavigate={onClose} />

      {isAddable(insp) && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="grid grid-cols-1 gap-1.5">
            <label htmlFor={`${uid}-name`} className={label}>Name</label>
            <Input
              id={`${uid}-name`}
              data-testid="add-repo-name"
              value={nameValue}
              autoComplete="off"
              onChange={(e) => setName(e.target.value)}
              className="h-10 text-[15px] md:h-9 md:text-sm"
            />
          </div>
          <div className="grid grid-cols-1 gap-1.5">
            <label htmlFor={`${uid}-id`} className={label}>Id</label>
            <Input
              id={`${uid}-id`}
              data-testid="add-repo-id"
              value={idValue}
              autoComplete="off"
              autoCapitalize="none"
              spellCheck={false}
              aria-invalid={!!idError || undefined}
              aria-describedby={`${uid}-id-err`}
              onChange={(e) => setId(e.target.value.trim().toLowerCase())}
              className="h-10 font-mono text-[15px] md:h-9 md:text-[13px]"
            />
            <p id={`${uid}-id-err`} role={idError ? 'alert' : undefined} className={cn('text-xs', idError ? 'text-destructive' : 'text-muted-foreground')}>
              {idError ?? 'Used in the URL: /r/' + (idValue || 'id')}
            </p>
          </div>
        </div>
      )}

      <label className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/40 max-md:min-h-11">
        <input
          type="checkbox"
          data-testid="add-repo-explore"
          checked={explore}
          onChange={(e) => setExplore(e.target.checked)}
          className="mt-0.5 size-4 shrink-0 accent-[var(--brand)]"
        />
        <span className="min-w-0 text-sm">
          <span className="font-medium">Explore now</span>
          <span className="mt-0.5 block text-xs leading-relaxed text-muted-foreground">
            Runs the explorer agent (real Claude run, ~$0.30) to detect test/lint commands and write context
          </span>
        </span>
      </label>

      {serverError && (
        <p role="alert" data-testid="add-repo-error" className="rounded-lg border border-status-fail/30 bg-status-fail/8 p-3 text-sm text-status-fail-text">
          {serverError}
        </p>
      )}

      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="ghost" className="max-md:h-11" onClick={onClose}>Cancel</Button>
        <Button type="submit" data-testid="add-repo-submit" disabled={!addable || add.isPending} className="max-md:h-11">
          {add.isPending && <LoaderCircleIcon className="animate-spin" />}
          Add repo
        </Button>
      </div>
    </form>
  )
}

/** Mounted once in RootLayout; open it with `useAddRepoDialog.getState().open()`. */
export function AddRepoDialog() {
  const { isOpen, close } = useAddRepoDialog()
  const [browsing, setBrowsing] = useState(false)
  useEffect(() => { if (!isOpen) setBrowsing(false) }, [isOpen])
  return (
    <ResponsiveModal
      open={isOpen}
      onOpenChange={(o) => !o && close()}
      title={browsing ? 'Choose a folder' : 'Add a repo'}
      description={browsing ? 'Browse the folders under your home folder.' : 'Point mifal at a local git repository. Its files stay where they are.'}
      wide={browsing}
    >
      <AddRepoForm onClose={close} browsing={browsing} setBrowsing={setBrowsing} />
    </ResponsiveModal>
  )
}
