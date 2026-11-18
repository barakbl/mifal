import { useEffect, useId, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CompassIcon, FileIcon, LoaderCircleIcon, SparklesIcon } from 'lucide-react'
import { Link, useNavigate } from 'react-router'
import { toast } from 'sonner'
import { create } from 'zustand'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api, HttpError, qk } from '@/lib/api/client'
import { FACTORY_NAME_RE, type CreateFactoryRequest } from '@/lib/api/types'
import { repoPath, useOptionalRepoId, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

type Source = 'template' | 'empty' | 'explore'

interface DialogState {
  open: boolean
  source: Source
  name: string
  /** when set, the dialog duplicates this factory */
  copyFrom: string | null
  show: (init?: { source?: Source; name?: string; copyFrom?: string | null }) => void
  setOpen: (open: boolean) => void
}

export const useNewFactoryDialog = create<DialogState>((set) => ({
  open: false,
  source: 'template',
  name: '',
  copyFrom: null,
  show: (init) =>
    set({ open: true, source: init?.source ?? 'template', name: init?.name ?? '', copyFrom: init?.copyFrom ?? null }),
  setOpen: (open) => set({ open }),
}))

export const openNewFactory = (init?: { source?: Source; name?: string }) => useNewFactoryDialog.getState().show(init)
export const openDuplicateFactory = (from: string) =>
  useNewFactoryDialog.getState().show({ copyFrom: from, name: `${from}-copy`.slice(0, 64) })

export function validateName(name: string, existing: string[]): string | null {
  if (!name) return null
  if (!FACTORY_NAME_RE.test(name)) {
    if (name.length > 64) return 'Name can be at most 64 characters.'
    if (!/^[a-zA-Z0-9]/.test(name)) return 'Name must start with a letter or number.'
    return 'Use only letters, numbers, dots, dashes and underscores.'
  }
  if (existing.some((n) => n.toLowerCase() === name.toLowerCase())) return `A factory named “${name}” already exists.`
  return null
}

const SOURCES: { value: Source; title: string; text: string; icon: typeof FileIcon; testid: string; badge?: string }[] = [
  {
    value: 'template', title: 'Template', icon: SparklesIcon, testid: 'new-factory-source-template', badge: 'Recommended',
    text: 'Plan, code, test and review, with a retry loop already wired up.',
  },
  {
    value: 'explore', title: 'Explore this repo', icon: CompassIcon, testid: 'new-factory-source-explore',
    text: 'An agent reads your code and drafts a tailored factory, checks and agent prompts. You review the draft before anything runs.',
  },
  {
    value: 'empty', title: 'Empty', icon: FileIcon, testid: 'new-factory-source-empty',
    text: 'A blank canvas. Add a Start node and build the graph yourself.',
  },
]

/** Mounted once in RootLayout; only renders inside a repo (its queries and navigation are repo-scoped). */
export function NewFactoryDialog() {
  const repo = useOptionalRepoId()
  return repo ? <NewFactoryDialogInner key={repo} /> : null
}

function NewFactoryDialogInner() {
  const { open, setOpen, source: initSource, name: initName, copyFrom } = useNewFactoryDialog()
  const [name, setName] = useState('')
  const [source, setSource] = useState<Source>('template')
  const [touched, setTouched] = useState(false)
  /** seq of the explore run that is already in progress (409) */
  const [runningExplore, setRunningExplore] = useState<{ seq: number | null } | null>(null)
  const qc = useQueryClient()
  const navigate = useNavigate()
  const repo = useRepoId()
  const groupId = useId()
  const { data } = useQuery({ queryKey: qk.factories(repo), queryFn: () => api.listFactories(repo), enabled: open })
  const existing = (data ?? []).map((f) => f.name)

  // reset form whenever the dialog is (re)opened
  useEffect(() => {
    if (!open) return
    let n = initName
    if (!n && initSource === 'template' && !copyFrom) n = ''
    setName(n)
    setSource(initSource)
    setTouched(false)
    setRunningExplore(null)
  }, [open, initName, initSource, copyFrom])

  const mutation = useMutation({
    mutationFn: (body: CreateFactoryRequest) => api.createFactory(repo, body),
    onSuccess: (detail) => {
      qc.invalidateQueries({ queryKey: qk.factories(repo) })
      toast.success(copyFrom ? `Duplicated as ${detail.name}` : `Created ${detail.name}`)
      setOpen(false)
      navigate(repoPath(repo, `/f/${encodeURIComponent(detail.name)}`))
    },
    onError: (e: Error) => toast.error('Could not create factory', { description: e.message }),
  })

  const explore = useMutation({
    mutationFn: () => api.explore(repo),
    onSuccess: (run) => {
      qc.invalidateQueries({ queryKey: qk.runtime(repo) })
      qc.invalidateQueries({ queryKey: qk.board(repo) })
      qc.invalidateQueries({ queryKey: qk.runs(repo, 'explore') })
      toast.success('Exploring the repo', { description: 'The draft factory appears when the run finishes.' })
      setOpen(false)
      navigate(repoPath(repo, `/runs/explore/${run.seq}`))
    },
    onError: async (e: Error) => {
      if (e instanceof HttpError && e.status === 409) {
        let seq: number | null = null
        try {
          const runs = await api.listRuns(repo, 'explore')
          seq = (runs.find((r) => r.status === 'running' || r.status === 'queued') ?? runs[0])?.seq ?? null
        } catch { /* link falls back to the plain message */ }
        setRunningExplore({ seq })
      } else toast.error('Could not start exploring', { description: e.message })
    },
  })

  const exploring = source === 'explore' && !copyFrom
  const error = validateName(name, existing)
  const canSubmit = exploring ? !explore.isPending : name.length > 0 && !error && !mutation.isPending
  const showError = !!error && (touched || name.length > 0)

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault()
    setTouched(true)
    if (!canSubmit) return
    if (exploring) {
      setRunningExplore(null)
      explore.mutate()
      return
    }
    mutation.mutate(copyFrom ? { name, source: 'copy', copy_from: copyFrom } : { name, source: source === 'empty' ? 'empty' : 'template' })
  }

  const title = copyFrom ? `Duplicate ${copyFrom}` : 'New factory'
  const description = copyFrom
    ? 'Choose a name for the copy.'
    : exploring
      ? 'Pick a starting point. The explorer names the factory after your repo.'
      : 'Name it, then pick a starting point.'

  return (
    <ResponsiveModal open={open} onOpenChange={setOpen} title={title} description={description}>
      <form onSubmit={submit} className="grid gap-5" noValidate>
        {!exploring && (
        <div className="grid gap-2">
          <label htmlFor={`${groupId}-name`} className="text-sm font-medium">Name</label>
          <Input
            id={`${groupId}-name`}
            data-testid="new-factory-name"
            value={name}
            autoFocus
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            placeholder="my-factory"
            aria-invalid={showError || undefined}
            aria-describedby={`${groupId}-hint`}
            onChange={(e) => setName(e.target.value.trim())}
            onBlur={() => setTouched(true)}
            className="h-10 font-mono text-[15px] md:h-9 md:text-sm"
          />
          <p
            id={`${groupId}-hint`}
            role={showError ? 'alert' : undefined}
            className={cn('min-h-4 text-xs', showError ? 'text-destructive' : 'text-muted-foreground')}
          >
            {showError ? error : 'Letters, numbers, dots, dashes and underscores.'}
          </p>
        </div>
        )}

        {!copyFrom && (
          <div role="radiogroup" aria-label="Start from" className="grid gap-2">
            {SOURCES.map((s) => {
              const selected = source === s.value
              return (
                <button
                  key={s.value}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  data-testid={s.testid}
                  data-selected={selected}
                  onClick={() => setSource(s.value)}
                  className={cn(
                    'group relative flex flex-col items-start gap-1.5 rounded-lg border p-3 text-left transition-colors outline-none max-md:min-h-11',
                    'hover:bg-muted/60 focus-visible:ring-3 focus-visible:ring-ring/40',
                    selected ? 'border-brand bg-brand/5 ring-1 ring-brand' : 'border-border',
                  )}
                >
                  {/* selection is shown by the brand border, ring and tint; the row wraps rather than squeezing the icon */}
                  <span className="flex w-full flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium">
                    <s.icon className={cn('size-4 shrink-0', selected ? 'text-brand' : 'text-muted-foreground')} />
                    {s.title}
                    {s.badge && <Badge variant="secondary" className="h-4 shrink-0 px-1.5 text-[10px]">{s.badge}</Badge>}
                  </span>
                  <span className="text-xs leading-snug text-muted-foreground">{s.text}</span>
                </button>
              )
            })}
          </div>
        )}

        {exploring && runningExplore && (
          <p role="alert" data-testid="explore-running" className="rounded-lg border border-status-warn/40 bg-status-warn/10 p-3 text-sm">
            An explore run is already in progress.{' '}
            {runningExplore.seq != null && (
              <Link
                to={repoPath(repo, `/runs/explore/${runningExplore.seq}`)}
                onClick={() => setOpen(false)}
                className="font-medium underline underline-offset-2"
              >
                View it
              </Link>
            )}
          </p>
        )}

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button type="button" variant="ghost" className="max-md:h-11" onClick={() => setOpen(false)}>Cancel</Button>
          <Button type="submit" data-testid="new-factory-submit" disabled={!canSubmit} className="max-md:h-11">
            {(mutation.isPending || explore.isPending) && <LoaderCircleIcon className="animate-spin" />}
            {copyFrom ? 'Duplicate' : exploring ? 'Explore repo' : 'Create factory'}
          </Button>
        </div>
      </form>
    </ResponsiveModal>
  )
}
