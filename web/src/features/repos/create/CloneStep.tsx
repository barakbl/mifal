import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { DownloadIcon, InfoIcon, LoaderCircleIcon, SearchIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import type { GitHubRepoItem } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { shellPath } from '../browser/copy'
import { CliCommand } from '../browser/FolderVerdict'
import { StepFrame } from '../browser/PanelFrame'
import { GithubMark } from '../GithubMark'
import { ago, parseRepoRef } from './lib'

export interface CloneStepProps {
  display: string
  /** the folder has nothing in it, so the repo may be cloned into it directly */
  empty: boolean
  onBack: () => void
  onClone: (fullName: string, intoNewFolder: boolean) => void
  /** a link inside was followed (closes the dialog) */
  onNavigate: () => void
  starting?: boolean
  error?: string | null
  now?: number
}

export function CloneStep({ display, empty, onBack, onClone, onNavigate, starting, error, now }: CloneStepProps) {
  const [query, setQuery] = useState('')
  const [picked, setPicked] = useState<string | null>(null)
  const [into, setInto] = useState<'new' | 'here'>('new')
  const repos = useQuery({ queryKey: qk.ghRepos(''), queryFn: async () => (await api.ghSearchRepos('')).repos, retry: false, staleTime: 30_000 })

  const ref = parseRepoRef(query)
  const q = query.trim().toLowerCase()
  let list: GitHubRepoItem[] = []
  if (repos.data) {
    if (ref) {
      const own = repos.data.filter((r) => r.full_name.toLowerCase() === ref.toLowerCase())
      list = own.length ? own : [{ full_name: ref, owner: ref.split('/')[0] ?? '', name: ref.split('/')[1] ?? '', private: false, description: 'Not one of yours: cloned as a public repo.', pushed_at: null, repo_id: null, already_added: false }]
    } else {
      list = repos.data.filter((r) => !q || r.full_name.toLowerCase().includes(q) || (r.description ?? '').toLowerCase().includes(q))
    }
  }
  const sel = list.find((r) => r.full_name === picked) ?? (ref && list.length === 1 ? list[0] : undefined)
  const added = sel?.repo_id ?? null
  const rname = sel?.full_name.split('/')[1] ?? 'name'
  const dest = into === 'here' ? display : `${display}/${rname}`
  const blocked = !sel || !!added || starting

  return (
    <StepFrame
      testId="clone-step"
      eyebrow={`Into ${display}`}
      title="Clone from GitHub"
      mono
      onBack={onBack}
      footer={
        <>
          <Button type="button" variant="outline" data-testid="clone-back" className="max-md:h-11" onClick={onBack}>Cancel</Button>
          <Button type="button" data-testid="clone-go" disabled={blocked} onClick={() => sel && onClone(sel.full_name, into === 'new')} className="max-md:h-11">
            {starting ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : <DownloadIcon aria-hidden />}
            Clone and add
          </Button>
        </>
      }
    >
      <div className="relative">
        <label htmlFor="clone-q" className="sr-only">Search your repos, or paste a URL or owner/name</label>
        <SearchIcon aria-hidden className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          id="clone-q"
          data-testid="clone-q"
          value={query}
          placeholder="Search, or paste a URL or owner/name"
          autoComplete="off"
          spellCheck={false}
          onChange={(e) => { setQuery(e.target.value); setPicked(null) }}
          className="h-10 pl-8 text-[15px] md:h-9 md:text-sm pointer-coarse:h-11"
        />
      </div>

      {repos.isPending && (
        <div role="status" aria-busy="true" data-testid="clone-loading" className="grid grid-cols-1 gap-2">
          <span className="sr-only">Loading your repos…</span>
          {[0, 1, 2, 3, 4].map((i) => <div key={i} className="grid gap-1.5 rounded-lg border p-3"><Skeleton className="h-4 w-2/5" /><Skeleton className="h-3.5 w-4/5" /></div>)}
        </div>
      )}
      {repos.isError && <p role="alert" data-testid="clone-failed" className="text-sm text-status-fail-text">Couldn’t load your GitHub repos. Check that gh is signed in, or paste a URL or owner/name.</p>}

      {repos.data && !list.length && (
        <div data-testid="clone-empty" className="grid justify-items-center gap-1 rounded-lg border border-dashed p-6 text-center text-sm">
          <SearchIcon aria-hidden className="size-5 text-muted-foreground" />
          <strong>No repo matches “{query.trim()}”</strong>
          <span className="text-muted-foreground">Search covers your own and your organisations’ repos. Paste a URL or owner/name for any other repo.</span>
        </div>
      )}

      {repos.data && list.length > 0 && (
        <>
          {ref && (
            <div role="status" data-testid="clone-recognised" className="flex items-start gap-2 rounded-lg border bg-muted/40 p-3 text-sm">
              <GithubMark className="mt-0.5 size-4 shrink-0" />
              <p>Recognised <b className="[overflow-wrap:anywhere]">{ref}</b> from the pasted {query.includes('github.com') ? 'URL' : 'name'}.</p>
            </div>
          )}
          <ul aria-label="Your repos, most recently pushed first" data-testid="repo-list" className="grid max-h-72 grid-cols-1 gap-1.5 overflow-y-auto">
            {list.map((r) => (
              <li key={r.full_name}>
                <button
                  type="button"
                  data-testid="repo-option"
                  aria-pressed={sel?.full_name === r.full_name}
                  data-repo={r.full_name}
                  onClick={() => setPicked(r.full_name)}
                  className={cn('flex w-full min-w-0 items-start gap-2 rounded-lg border p-3 text-left text-sm hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 pointer-coarse:min-h-11', sel?.full_name === r.full_name && 'border-l-4 border-l-brand bg-brand/5')}
                >
                  <GithubMark className="mt-0.5 size-4 shrink-0 text-muted-foreground" />
                  <span className="grid min-w-0 flex-1 gap-0.5">
                    <span className="flex flex-wrap items-center gap-1.5">
                      <span className="font-medium [overflow-wrap:anywhere]">{r.full_name}</span>
                      <span className="rounded-full bg-muted px-1.5 text-xs text-muted-foreground">{r.private ? 'Private' : 'Public'}</span>
                      {r.repo_id && <span className="rounded-full bg-status-ok/10 px-1.5 text-xs text-status-ok-text">Added</span>}
                    </span>
                    {r.description && <span className="line-clamp-2 text-xs text-muted-foreground [overflow-wrap:anywhere]">{r.description}</span>}
                    <span className="text-xs text-muted-foreground">{r.pushed_at ? `Pushed ${ago(r.pushed_at, now)}` : 'Last push unknown'}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}

      {sel && added && (
        <div role="status" data-testid="clone-added" className="flex items-start gap-2 rounded-lg border bg-muted/40 p-3 text-sm">
          <InfoIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-brand" />
          <p><b>{sel.full_name} is already added</b> as ‘{added}’. <Link to={repoPath(added)} onClick={onNavigate} className="touch-target-inline font-medium underline underline-offset-2">Open it</Link></p>
        </div>
      )}

      {sel && !added && (
        <fieldset className="grid grid-cols-1 gap-2 border-0 p-0">
          <legend className="mb-1.5 text-sm font-medium">Clone into</legend>
          <label className={cn('flex min-h-11 cursor-pointer items-start gap-2 rounded-lg border p-3 text-sm', into === 'new' && 'border-brand bg-brand/5')}>
            <input type="radio" name="clone-into" data-testid="into-new" checked={into === 'new'} onChange={() => setInto('new')} className="mt-1 size-4 accent-[var(--brand)]" />
            <span className="min-w-0">A new folder <span className="font-mono text-[13px] [overflow-wrap:anywhere]">{display}/{rname}</span><span className="block text-xs text-muted-foreground">Created for you</span></span>
          </label>
          <label className={cn('flex min-h-11 items-start gap-2 rounded-lg border p-3 text-sm', empty ? 'cursor-pointer' : 'opacity-60', into === 'here' && 'border-brand bg-brand/5')}>
            <input type="radio" name="clone-into" data-testid="into-here" checked={into === 'here'} disabled={!empty} onChange={() => setInto('here')} className="mt-1 size-4 accent-[var(--brand)]" />
            <span className="min-w-0"><span className="font-mono text-[13px] [overflow-wrap:anywhere]">{display}</span> itself<span className="block text-xs text-muted-foreground">{empty ? 'The folder is empty' : 'Only for an empty folder'}</span></span>
          </label>
        </fieldset>
      )}

      {!added && <CliCommand command={`mifal repo add --clone ${sel?.full_name ?? 'owner/name'} ${shellPath(sel ? dest : `${display}/name`)}`} />}

      {error && <p role="alert" data-testid="clone-error" className="rounded-lg border border-status-fail/30 bg-status-fail/8 p-3 text-sm text-status-fail-text">{error}</p>}
    </StepFrame>
  )
}
