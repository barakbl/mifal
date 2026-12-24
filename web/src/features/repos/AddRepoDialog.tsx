import { useEffect, useId, useState } from 'react'
import { useAutoFocus, useIsMobile } from '@/hooks/use-mobile'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { FolderSearchIcon, LoaderCircleIcon, XIcon } from 'lucide-react'
import { useNavigate } from 'react-router'
import { create } from 'zustand'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { api, qk } from '@/lib/api/client'
import type { FolderVerdict, FolderVerdictKind } from '@/lib/api/types'
import { repoPath, RepoScope } from '@/lib/repo'
import { NewTicketDialog } from '@/features/board/NewTicketDialog'
import { Kickoff } from './create/Kickoff'
import { cn } from '@/lib/utils'
import { FolderBrowser } from './browser/FolderBrowser'
import { FolderWorkspace } from './browser/FolderWorkspace'
import { PanelMode } from './browser/PanelFrame'
import { CloneStep } from './create/CloneStep'
import { CreateFlow, startErrorText } from './create/CreateFlow'
import { JobProgress } from './create/JobProgress'
import { jobKindOf, type RepoJobKind } from './create/lib'
import { isAddable, tildify } from './lib'
import { InspectionCard, PathField, usePathInspection } from './PathField'
import { useAddRepo, validateRepoId } from './useAddRepo'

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

export { validateRepoId }

/** What the dialog shows. `form` is the path field; the rest start from the folder browser. */
export type AddRepoView =
  | { name: 'form' }
  | { name: 'browse' }
  | { name: 'create'; kind: RepoJobKind; path: string; display: string }
  | { name: 'clone'; path: string; display: string; empty: boolean }
  | { name: 'progress'; path: string; resumed: boolean }
  | { name: 'kickoff'; repo: string; project: string }
  /** the first ticket of the new project: the dialog hides and the New ticket flow opens in that repo */
  | { name: 'ticket'; repo: string; project: string; text: string }

function AddRepoForm({ onClose, view, setView }: { onClose: () => void; view: AddRepoView; setView: (v: AddRepoView) => void }) {
  const autoFocusOk = useAutoFocus()
  const mobile = useIsMobile()
  const uid = useId()
  const qc = useQueryClient()
  const [path, setPath] = useState('')
  const [id, setId] = useState<string | null>(null) // null = follow the suggestion
  const [name, setName] = useState<string | null>(null)
  const [explore, setExplore] = useState(true)
  const [browseAt, setBrowseAt] = useState('')
  const [cloneError, setCloneError] = useState<string | null>(null)

  const state = usePathInspection(path)
  const insp = state.inspection
  const idValue = id ?? insp?.suggested_id ?? ''
  const nameValue = name ?? insp?.suggested_name ?? ''
  const idError = id !== null || idValue ? validateRepoId(idValue) : null
  const addable = isAddable(insp) && !validateRepoId(idValue)

  const addRepo = useAddRepo(onClose)
  const serverError = addRepo.error
  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    if (!addable || addRepo.pending) return
    addRepo.add({ path: insp!.path, id: idValue, name: nameValue, explore })
  }

  /** The folder the browser was looking at: its verdict is cached, so no new request. */
  const folderOf = (p: string) => {
    const v = qc.getQueryData<FolderVerdict>(qk.fsVerdict(p))
    return { display: v?.display ?? tildify(p), empty: v?.verdict === 'empty' }
  }
  /** A job already going (or failed) for the folder comes back instead of a new form (R34). */
  const resumeOr = async (p: string, otherwise: () => void) => {
    const job = await qc.fetchQuery({ queryKey: qk.addJob(p), queryFn: () => api.getAddJobFor(p), staleTime: 0 }).catch(() => null)
    if (job && job.status !== 'done') setView({ name: 'progress', path: p, resumed: true })
    else otherwise()
  }
  const cloneStart = useMutation({
    mutationFn: ({ folder, full }: { folder: string; full: string }) => api.startAddJob({ kind: 'clone', folder, source: full }),
    onSuccess: (job, v) => { qc.setQueryData(qk.addJob(v.folder), job); setView({ name: 'progress', path: v.folder, resumed: false }) },
    onError: (e) => setCloneError(startErrorText(e)),
  })

  const onCreate = (kind: FolderVerdictKind, p: string) => {
    const k = jobKindOf(kind)
    if (!k) return
    const f = folderOf(p)
    setBrowseAt(f.display)
    void resumeOr(p, () => setView({ name: 'create', kind: k, path: p, display: f.display }))
  }
  const onClone = (p: string) => {
    const f = folderOf(p)
    setBrowseAt(f.display)
    setCloneError(null)
    void resumeOr(p, () => setView({ name: 'clone', path: p, display: f.display, empty: f.empty }))
  }

  const backToBrowser = () => setView({ name: 'browse' })
  const step: React.ReactNode =
    view.name === 'create' ? (
      <CreateFlow kind={view.kind} path={view.path} display={view.display} onBack={backToBrowser} onStarted={() => setView({ name: 'progress', path: view.path, resumed: false })} />
    ) : view.name === 'clone' ? (
      <CloneStep
        display={view.display}
        empty={view.empty}
        onBack={backToBrowser}
        onNavigate={onClose}
        starting={cloneStart.isPending}
        error={cloneError}
        onClone={(full, into) => { setCloneError(null); cloneStart.mutate({ folder: into ? `${view.path.replace(/\/$/, '')}/${full.split('/')[1] ?? ''}` : view.path, full }) }}
      />
    ) : view.name === 'progress' ? (
      <JobProgress path={view.path} resumed={view.resumed} onNavigate={onClose} onKickoff={(repo, project) => setView({ name: 'kickoff', repo, project })} />
    ) : view.name === 'kickoff' ? (
      <Kickoff name={view.project} onLater={onClose} onPlan={(text) => setView({ name: 'ticket', repo: view.repo, project: view.project, text })} />
    ) : null

  // desktop: the column workspace is both the path field and the browser; the steps open in its right panel, the columns stay.
  // Same element position for every view, so the columns (and the folder they hold) are not remounted between steps.
  if (!mobile && view.name !== 'ticket') {
    const inPanel = view.name !== 'form' && view.name !== 'browse'
    return (
      <FolderWorkspace
        initialPath={browseAt || path.trim()}
        onClose={onClose}
        onNavigate={onClose}
        onCreate={onCreate}
        onClone={onClone}
        panel={inPanel ? <PanelMode.Provider value>{step}</PanelMode.Provider> : undefined}
        // the job and the kickoff belong to the folder: the columns do not leave them
        onLeavePanel={() => setView({ name: 'browse' })}
        lockColumns={view.name === 'progress' || view.name === 'kickoff'}
      />
    )
  }
  if (view.name === 'browse') {
    return (
      <FolderBrowser
        initialPath={browseAt || path.trim()}
        onBack={() => setView({ name: 'form' })}
        onNavigate={onClose}
        onChoose={(display) => { setPath(display); addRepo.clearError(); setView({ name: 'form' }) }}
        onCreate={onCreate}
        onClone={onClone}
      />
    )
  }
  if (step) return step
  if (view.name === 'ticket') return null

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
              onChange={(v) => { setPath(v); addRepo.clearError() }}
            />
          </div>
          <Button type="button" variant="outline" data-testid="add-repo-browse" onClick={() => setView({ name: 'browse' })} className="h-10 shrink-0 md:h-9 pointer-coarse:h-11">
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
        <Button type="submit" data-testid="add-repo-submit" disabled={!addable || addRepo.pending} className="max-md:h-11">
          {addRepo.pending && <LoaderCircleIcon className="animate-spin" />}
          Add repo
        </Button>
      </div>
    </form>
  )
}

const VIEW_TEXT: Record<AddRepoView['name'], { title: string; description: string }> = {
  form: { title: 'Add a repo', description: 'Point mifal at a local git repository. Its files stay where they are.' },
  browse: { title: 'Choose a folder', description: 'Browse the folders under your home folder.' },
  create: { title: 'Create a repo', description: 'Create the GitHub repo and add it to mifal.' },
  clone: { title: 'Clone from GitHub', description: 'Pick a repo to clone and add to mifal.' },
  progress: { title: 'Your repo', description: 'Each step is kept, so a failed one can be retried.' },
  kickoff: { title: 'Your first ticket', description: 'Tell the planner what you are building.' },
  ticket: { title: 'New ticket', description: 'The first ticket for your new project.' },
}

/** Mounted once in RootLayout; open it with `useAddRepoDialog.getState().open()`. */
export function AddRepoDialog() {
  const { isOpen, close } = useAddRepoDialog()
  const mobile = useIsMobile()
  const [view, setView] = useState<AddRepoView>({ name: 'form' })
  useEffect(() => { if (!isOpen) setView({ name: 'form' }) }, [isOpen])
  const text = VIEW_TEXT[view.name]
  const navigate = useNavigate()
  const workspace = !mobile && view.name !== 'ticket'
  return (
    <>
    {mobile ? (
      <ResponsiveModal
        open={isOpen && view.name !== 'ticket'}
        onOpenChange={(o) => !o && close()}
        title={text.title}
        description={text.description}
        wide={view.name !== 'form'}
      >
        <AddRepoForm onClose={close} view={view} setView={setView} />
      </ResponsiveModal>
    ) : (
      // desktop: a full-window surface. The workspace has its own header; the other steps get a plain one and a centred column.
      <Dialog open={isOpen && view.name !== 'ticket'} onOpenChange={(o) => !o && close()}>
        <DialogContent
          showCloseButton={false}
          data-testid="add-repo-surface"
          className="top-0 left-0 flex h-dvh max-h-none w-screen max-w-none translate-x-0 translate-y-0 flex-col gap-0 overflow-hidden rounded-none p-0 pt-(--safe-top) pr-(--safe-right) pb-(--safe-bottom) pl-(--safe-left) ring-0 sm:max-w-none"
        >
          {!workspace && (
            <div className="flex items-start justify-between gap-4 border-b px-4 py-3">
              <div className="min-w-0">
                <DialogTitle className="text-lg font-semibold">{text.title}</DialogTitle>
                <DialogDescription>{text.description}</DialogDescription>
              </div>
              <Button type="button" variant="ghost" size="icon" aria-label="Close" onClick={close} className="shrink-0"><XIcon aria-hidden /></Button>
            </div>
          )}
          {/* one stable position for the form: switching to Create or Clone must not remount it (it holds the folder to come back to) */}
          <div className={workspace ? 'flex min-h-0 flex-1 flex-col' : 'min-h-0 flex-1 overflow-y-auto p-6'}>
            <div className={workspace ? 'flex min-h-0 flex-1 flex-col' : 'mx-auto w-full max-w-2xl'}>
              <AddRepoForm onClose={close} view={view} setView={setView} />
            </div>
          </div>
        </DialogContent>
      </Dialog>
    )}
    {view.name === 'ticket' && (
      <RepoScope repo={view.repo}>
        <NewTicketDialog
          open={isOpen}
          kickoff={{ text: view.text, name: view.project }}
          onOpenChange={(o) => { if (!o) { close(); navigate(repoPath(view.repo)) } }}
        />
      </RepoScope>
    )}
    </>
  )
}
