import { useId, useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { AlertTriangleIcon, CheckIcon, ChevronDownIcon, ChevronRightIcon, GlobeIcon, LoaderCircleIcon, LockIcon, ShieldIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import type { RepoVisibility } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { shellPath } from '../browser/copy'
import { CliCommand } from '../browser/FolderVerdict'
import { useDebounced } from '../PathField'
import { folderName, GITIGNORE_TEMPLATES, LICENSES, ownerOptions, validRepoName, type OwnerOption, type RepoJobKind } from './lib'

export interface StarterFiles { readme: boolean; gitignore: string; license: string }

export interface RepoDraft {
  owner: string
  name: string
  visibility: RepoVisibility
  description: string
  starter: StarterFiles
}

const label = 'text-sm font-medium'
const field = 'grid grid-cols-1 gap-1.5'
const inputCls = 'h-10 text-[15px] md:h-9 md:text-sm pointer-coarse:h-11'
const selectCls = 'h-10 w-full rounded-lg border border-input bg-transparent px-2.5 text-[15px] md:h-9 md:text-sm pointer-coarse:h-11 dark:bg-input/30'

function Avatar({ o }: { o: OwnerOption }) {
  return (
    <span
      aria-hidden
      className={cn('grid size-6 shrink-0 place-items-center text-[10px] font-semibold', o.kind === 'org' ? 'rounded-md bg-accent text-accent-foreground' : 'rounded-full bg-brand/15 text-brand')}
    >
      {o.login.slice(0, 2).toUpperCase()}
    </span>
  )
}

function OwnerPicker({ owners, value, onChange }: { owners: OwnerOption[]; value: string; onChange: (login: string) => void }) {
  const uid = useId()
  const [open, setOpen] = useState(false)
  const cur = owners.find((o) => o.login === value) ?? owners[0]
  const opt = (o: OwnerOption) => (
    <li key={o.login} role="option" aria-selected={o.login === value}>
      <button
        type="button"
        data-testid={`owner-${o.login}`}
        onClick={() => { onChange(o.login); setOpen(false) }}
        className="flex min-h-10 w-full items-center gap-2 rounded-md px-2 text-left text-sm hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 pointer-coarse:min-h-11"
      >
        <Avatar o={o} />
        <span className="min-w-0 flex-1 truncate">{o.login}</span>
        {o.login === value && <CheckIcon aria-hidden className="size-4 shrink-0 text-brand" />}
      </button>
    </li>
  )
  const users = owners.filter((o) => o.kind === 'user')
  const orgs = owners.filter((o) => o.kind === 'org')
  return (
    <div className="relative">
      <button
        type="button"
        id={`${uid}-btn`}
        data-testid="owner-btn"
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`Owner: ${cur?.login ?? value}`}
        onClick={() => setOpen((o) => !o)}
        className="flex h-10 w-full items-center gap-2 rounded-lg border border-input px-2.5 text-left text-sm focus-visible:ring-3 focus-visible:ring-ring/50 md:h-9 pointer-coarse:h-11 dark:bg-input/30"
      >
        {cur && <Avatar o={cur} />}
        <span className="min-w-0 flex-1 truncate">{cur?.login ?? value}</span>
        <span className="text-xs text-muted-foreground">{cur?.kind === 'org' ? 'organisation' : 'you'}</span>
        <ChevronDownIcon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      </button>
      {open && (
        <ul role="listbox" aria-label="Owner" data-testid="owner-list" className="absolute inset-x-0 top-full z-20 mt-1 max-h-64 overflow-y-auto rounded-lg border bg-popover p-1 text-popover-foreground shadow-md">
          <li role="presentation" className="px-2 py-1 text-xs font-medium text-muted-foreground">You</li>
          {users.map(opt)}
          {orgs.length > 0 && <li role="presentation" className="px-2 py-1 text-xs font-medium text-muted-foreground">Your organisations</li>}
          {orgs.map(opt)}
        </ul>
      )}
    </div>
  )
}

export interface NewRepoFormProps {
  kind: RepoJobKind
  display: string
  /** what was typed before (Back from the review comes here again) */
  initial?: RepoDraft | null
  onBack: () => void
  onNext: (draft: RepoDraft) => void
  /** the job is being started (create / history go straight to it) */
  starting?: boolean
  error?: string | null
  /** milliseconds the name check waits after typing */
  debounceMs?: number
}

const TITLES: Partial<Record<RepoJobKind, string>> = { create: 'New GitHub repo', files: 'GitHub repo for these files', history: 'GitHub repo for this history' }
const NEXT: Partial<Record<RepoJobKind, string>> = { create: 'Create and push', files: 'Review files', history: 'Create and push' }

export function NewRepoForm({ kind, display, initial, onBack, onNext, starting, error, debounceMs = 300 }: NewRepoFormProps) {
  const uid = useId()
  const owners = useQuery({ queryKey: qk.ghOwners, queryFn: api.ghOwners, staleTime: 60_000, retry: false })
  // the owner and visibility used last time (R45); the server saves them when a job starts
  const options = useQuery({ queryKey: qk.addOptions, queryFn: api.addOptions, staleTime: 60_000, retry: false })
  const [owner, setOwner] = useState<string | null>(initial?.owner ?? null)
  const [name, setName] = useState(() => initial?.name ?? folderName(display).replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^-+|-+$/g, ''))
  const [visibility, setVisibility] = useState<RepoVisibility | null>(initial?.visibility ?? null)
  const [description, setDescription] = useState(initial?.description ?? '')
  const [starterOpen, setStarterOpen] = useState(false)
  const [starter, setStarter] = useState<StarterFiles>(initial?.starter ?? { readme: true, gitignore: 'None', license: 'None' })

  const last = options.data
  const list = useMemo(() => (owners.data ? ownerOptions(owners.data) : []), [owners.data])
  const lastOwner = last?.owner
  const ownerValue =
    owner ?? (lastOwner && list.some((o) => o.login === lastOwner) ? lastOwner : (list.find((o) => o.kind === 'user') ?? list[0])?.login ?? '')
  const vis: RepoVisibility = visibility ?? last?.visibility ?? 'private'

  const trimmed = name.trim()
  const key = `${ownerValue}/${trimmed}`
  const debounced = useDebounced(key, debounceMs)
  const settled = debounced === key
  const valid = trimmed !== '' && validRepoName(trimmed)
  const check = useQuery({
    queryKey: qk.ghNameFree(ownerValue, trimmed),
    queryFn: () => api.ghNameFree(ownerValue, trimmed),
    enabled: valid && settled && ownerValue !== '',
    staleTime: 30_000,
    retry: false,
  })
  type NameState = 'empty' | 'bad' | 'checking' | 'taken' | 'free' | 'unknown'
  let state: NameState
  if (!trimmed) state = 'empty'
  else if (!valid) state = 'bad'
  else if (check.isError && settled) state = 'unknown'
  else if (!settled || !check.data) state = 'checking'
  else state = check.data.free ? 'free' : 'taken'
  const blocked = state !== 'free' && state !== 'unknown'

  const hintCls = 'flex items-start gap-1.5 text-xs'
  const warnIcon = <AlertTriangleIcon aria-hidden className="mt-0.5 size-3.5 shrink-0" />
  let hint: React.ReactNode
  if (state === 'empty') hint = <p id={`${uid}-hint`} className={cn(hintCls, 'text-status-fail-text')}>{warnIcon}Give the repo a name.</p>
  else if (state === 'bad') hint = <p id={`${uid}-hint`} role="alert" className={cn(hintCls, 'text-status-fail-text')}>{warnIcon}Use letters, digits, “.”, “-” or “_”.</p>
  else if (state === 'checking') hint = <p id={`${uid}-hint`} aria-live="polite" className={cn(hintCls, 'text-muted-foreground')}>Checking {key} on GitHub…</p>
  else if (state === 'taken') {
    hint = (
      <p id={`${uid}-hint`} role="alert" data-testid="name-taken" className={cn(hintCls, 'text-status-fail-text')}>
        {warnIcon}
        <span>
          {key} already exists on GitHub.{' '}
          <button type="button" className="touch-target-inline font-medium underline underline-offset-2" onClick={() => setName(`${trimmed}-2`)}>Use {trimmed}-2</button>
        </span>
      </p>
    )
  } else if (state === 'unknown') {
    hint = <p id={`${uid}-hint`} className={cn(hintCls, 'text-muted-foreground')}>Couldn’t check the name on GitHub. If it is taken, the push step will say so.</p>
  } else {
    hint = <p id={`${uid}-hint`} data-testid="name-free" aria-live="polite" className={cn(hintCls, 'text-status-ok-text')}><CheckIcon aria-hidden className="mt-0.5 size-3.5 shrink-0" />{key} is free</p>
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    if (blocked || !ownerValue || starting) return
    onNext({ owner: ownerValue, name: trimmed, visibility: vis, description: description.trim(), starter })
  }

  const seg = (v: RepoVisibility, Icon: typeof LockIcon, text: string) => (
    <button
      type="button"
      data-testid={`vis-${v}`}
      aria-pressed={vis === v}
      onClick={() => setVisibility(v)}
      className={cn('flex h-10 flex-1 items-center justify-center gap-1.5 rounded-md text-sm font-medium focus-visible:ring-3 focus-visible:ring-ring/50 md:h-8 pointer-coarse:h-11', vis === v ? 'bg-background shadow-sm' : 'text-muted-foreground')}
    >
      <Icon aria-hidden className="size-4" />{text}
    </button>
  )
  const summary = [starter.readme && 'README', starter.gitignore !== 'None' && `.gitignore ${starter.gitignore}`, starter.license !== 'None' && starter.license].filter(Boolean).join(' · ') || 'none'

  return (
    <form onSubmit={submit} noValidate className="grid grid-cols-1 gap-4" data-testid="new-repo-form">
      <div className="min-w-0">
        <h3 className="text-sm font-semibold">{TITLES[kind]}</h3>
        <p className="truncate font-mono text-xs text-muted-foreground">{display}</p>
      </div>

      <div className={field}>
        <span className={label}>Owner</span>
        {owners.isPending ? <Skeleton className="h-10 w-full" />
          : owners.isError ? <p role="alert" className="text-sm text-status-fail-text">Couldn’t load your GitHub accounts. Check that gh is signed in.</p>
          : <OwnerPicker owners={list} value={ownerValue} onChange={setOwner} />}
      </div>

      <div className={field}>
        <label htmlFor={`${uid}-name`} className={label}>Repository name</label>
        <div className="flex items-center gap-1.5">
          <span className="max-w-[40%] shrink-0 truncate text-sm text-muted-foreground">{ownerValue}/</span>
          <Input
            id={`${uid}-name`}
            data-testid="repo-name"
            value={name}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-invalid={state === 'taken' || state === 'bad' || undefined}
            aria-describedby={`${uid}-hint`}
            onChange={(e) => setName(e.target.value)}
            className={inputCls}
          />
        </div>
        {hint}
      </div>

      <div className={field}>
        <span className={label} id={`${uid}-vis`}>Visibility</span>
        <div role="group" aria-labelledby={`${uid}-vis`} className="flex gap-1 rounded-lg bg-muted p-1">
          {seg('private', LockIcon, 'Private')}{seg('public', GlobeIcon, 'Public')}
        </div>
        {lastOwner && owner === null && visibility === null && <p className="text-xs text-muted-foreground">Starts with your last choice: {lastOwner} · {last?.visibility ?? 'private'}.</p>}
      </div>

      {vis === 'public' && (
        <div role="status" data-testid="public-warning" className="flex items-start gap-2 rounded-lg border border-status-warn/40 bg-status-warn/10 p-3 text-sm">
          <ShieldIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-status-warn-text" />
          <p>
            <b>Public: anyone can read the code.</b>{' '}
            {kind === 'create' && 'Only the starter files are pushed now.'}
            {kind === 'files' && `The secret guard lists every file in ${folderName(display)} and flags likely secrets before the push; you confirm the list.`}
            {kind === 'history' && `The whole commit history of ${folderName(display)} is pushed, and nothing in it is checked for secrets. Look through it first.`}
          </p>
        </div>
      )}

      <div className={field}>
        <label htmlFor={`${uid}-desc`} className={label}>Description <span className="font-normal text-muted-foreground">(optional)</span></label>
        <Input id={`${uid}-desc`} data-testid="repo-desc" value={description} placeholder="One line about the project" onChange={(e) => setDescription(e.target.value)} className={inputCls} />
      </div>

      {kind !== 'history' && (
        <div className="rounded-lg border">
          <button
            type="button"
            data-testid="starter-toggle"
            aria-expanded={starterOpen}
            aria-controls={`${uid}-starter`}
            onClick={() => setStarterOpen((o) => !o)}
            className="flex min-h-11 w-full items-center gap-2 rounded-lg px-3 text-left text-sm font-medium focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <ChevronRightIcon aria-hidden className={cn('size-4 shrink-0 transition-transform', starterOpen && 'rotate-90')} />
            <span>Starter files</span>
            <span className="min-w-0 flex-1 truncate text-right text-xs font-normal text-muted-foreground">{summary}</span>
          </button>
          {starterOpen && (
            <div id={`${uid}-starter`} data-testid="starter-files" className="grid grid-cols-1 gap-3 border-t p-3">
              <label className="flex min-h-8 cursor-pointer items-start gap-2 text-sm pointer-coarse:min-h-11">
                <input type="checkbox" data-testid="sf-readme" checked={starter.readme} onChange={(e) => setStarter({ ...starter, readme: e.target.checked })} className="mt-0.5 size-4 accent-[var(--brand)]" />
                <span>README.md <span className="text-muted-foreground">with the name and description</span></span>
              </label>
              <div className={field}>
                <label htmlFor={`${uid}-gi`} className="text-xs font-medium">.gitignore template</label>
                <select id={`${uid}-gi`} data-testid="sf-gitignore" value={starter.gitignore} onChange={(e) => setStarter({ ...starter, gitignore: e.target.value })} className={selectCls}>
                  {GITIGNORE_TEMPLATES.map((o) => <option key={o}>{o}</option>)}
                </select>
              </div>
              <div className={field}>
                <label htmlFor={`${uid}-lic`} className="text-xs font-medium">License</label>
                <select id={`${uid}-lic`} data-testid="sf-license" value={starter.license} onChange={(e) => setStarter({ ...starter, license: e.target.value })} className={selectCls}>
                  {LICENSES.map((o) => <option key={o}>{o}</option>)}
                </select>
              </div>
            </div>
          )}
        </div>
      )}

      <CliCommand command={`mifal repo add --create ${shellPath(display)} --owner ${ownerValue} --${vis}`} />

      {error && <p role="alert" data-testid="form-error" className="rounded-lg border border-status-fail/30 bg-status-fail/8 p-3 text-sm text-status-fail-text">{error}</p>}

      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="outline" data-testid="form-cancel" className="max-md:h-11" onClick={onBack}>Cancel</Button>
        <Button type="submit" data-testid="form-next" disabled={blocked || !ownerValue || starting} className="max-md:h-11">
          {starting && <LoaderCircleIcon className="animate-spin" aria-hidden />}
          {NEXT[kind]}<ChevronRightIcon aria-hidden />
        </Button>
      </div>
    </form>
  )
}
