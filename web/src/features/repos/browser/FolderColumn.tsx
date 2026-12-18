import { BanIcon, ChevronRightIcon, FolderIcon, GitBranchIcon, LockIcon, SearchXIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import type { FolderEntry, FolderListing } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { PROBLEM_COPY, type BrowseProblem } from './copy'

const entryBtn = 'flex w-full min-w-0 items-center gap-2 rounded-lg px-2 text-left text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 min-h-10 pointer-coarse:min-h-11'

function Entry({ e, col, selected, deepest, onGo, onNavigate }: {
  e: FolderEntry; col: number; selected: boolean; deepest: boolean; onGo: (p: string) => void; onNavigate: () => void
}) {
  const filled = selected && deepest
  return (
    <li className="flex min-w-0 items-center gap-1">
      <button
        type="button"
        data-testid="folder-entry"
        data-entry={e.name}
        data-col={col}
        data-path={e.path}
        aria-current={selected || undefined}
        onClick={() => onGo(e.path)}
        className={cn(entryBtn, 'flex-1', filled ? 'bg-brand text-brand-foreground' : selected ? 'bg-muted' : 'hover:bg-muted')}
      >
        {e.is_git
          ? <GitBranchIcon aria-hidden className={cn('size-4 shrink-0', filled ? 'text-brand-foreground' : 'text-brand')} />
          : <FolderIcon aria-hidden className={cn('size-4 shrink-0', !filled && 'text-muted-foreground')} />}
        <span className="min-w-0 flex-1">
          <span className={cn('block truncate text-[13px]', e.name.startsWith('.') && 'italic')}>{e.name}</span>
          {e.is_git && (
            <span className={cn('flex items-center gap-1 truncate text-xs', filled ? 'text-brand-foreground/80' : 'text-muted-foreground')}>
              {e.github ?? 'git · no GitHub remote'}
            </span>
          )}
        </span>
        <ChevronRightIcon aria-hidden className={cn('size-4 shrink-0', !filled && 'text-muted-foreground')} />
      </button>
      {e.repo_id && (
        <Link
          to={repoPath(e.repo_id)}
          onClick={onNavigate}
          data-testid="entry-added"
          className="inline-flex min-h-8 shrink-0 items-center rounded-full bg-status-ok/10 px-2 text-xs font-medium text-status-ok-text pointer-coarse:min-h-11"
        >
          Added
        </Link>
      )}
    </li>
  )
}

function Group({ label, entries, ...rest }: { label: string; entries: FolderEntry[]; col: number; selected: string; deepest: boolean; onGo: (p: string) => void; onNavigate: () => void }) {
  if (entries.length === 0) return null
  return (
    <li role="presentation" className="grid grid-cols-1">
      <h3 className="px-2 pt-2 pb-1 text-xs text-muted-foreground">{label}</h3>
      <ul className="grid grid-cols-1">
        {entries.map((e) => <Entry key={e.path} e={e} col={rest.col} selected={rest.selected === e.path} deepest={rest.deepest} onGo={rest.onGo} onNavigate={rest.onNavigate} />)}
      </ul>
    </li>
  )
}

export interface FolderColumnProps {
  index: number
  title: string
  /** the folder's own column is the last one: no entry in the column to its left holds it */
  listing?: FolderListing
  loading?: boolean
  error?: { problem: BrowseProblem; back: { label: string; path: string } }
  /** the highlighted entry's path */
  selected: string
  /** the highlighted entry opens the column to the right: filled in the brand colour */
  deepest: boolean
  showHidden: boolean
  /** a folder with no folders in it: `empty` (nothing at all: a place for a new project) or `files` (it holds files, or is a repo) */
  noFolders?: 'empty' | 'files'
  /** the New folder row, at the top of the column */
  top?: React.ReactNode
  busy?: boolean
  onGo: (p: string) => void
  onNavigate: () => void
  onRetry?: () => void
}

/** One level of the workspace: a small-caps header, the Repos and Folders groups, and how many hidden folders are left out. */
export function FolderColumn({ index, title, listing, loading, error, selected, deepest, showHidden, noFolders = 'empty', top, busy, onGo, onNavigate, onRetry }: FolderColumnProps) {
  const n = listing?.entries.length ?? 0
  let body: React.ReactNode
  if (error) {
    const Icon = error.problem === 'unreadable' ? LockIcon : error.problem === 'not_found' ? SearchXIcon : BanIcon
    const copy = PROBLEM_COPY[error.problem]
    body = (
      <div role="alert" data-testid={`browser-${error.problem}`} className="grid grid-cols-1 justify-items-center gap-2 px-3 pt-10 text-center">
        <Icon aria-hidden className="size-4 text-status-fail-text" />
        <p className="pt-3 text-sm font-semibold text-status-fail-text">{copy.title}</p>
        <p className="text-sm text-muted-foreground">{copy.body}</p>
        <Button type="button" variant="outline" size="sm" data-testid="browser-back-home" onClick={() => onGo(error.back.path)} className="mt-1 pointer-coarse:h-11">{error.back.label}</Button>
        {error.problem === 'other' && onRetry && <Button type="button" variant="ghost" size="sm" onClick={onRetry} className="pointer-coarse:h-11">Retry</Button>}
      </div>
    )
  } else if (loading || !listing) {
    body = (
      <div data-testid="column-loading" aria-busy="true" className="grid grid-cols-1 gap-2 px-3 pt-1">
        <span role="status" className="text-sm text-muted-foreground">Loading folder…</span>
        {[70, 45, 85, 55, 40, 75, 45].map((w, i) => <Skeleton key={i} className="h-3.5" style={{ width: `${w}%` }} />)}
      </div>
    )
  } else if (n === 0) {
    body = (
      <div data-testid="browser-empty" className="grid grid-cols-1 justify-items-center gap-2 px-3 pt-10 text-center">
        <FolderIcon aria-hidden className="size-4 text-muted-foreground" />
        <p className="pt-3 text-sm font-semibold">{noFolders === 'empty' ? 'Empty folder' : 'No folders here'}</p>
        <p className="text-sm text-muted-foreground">{noFolders === 'empty' ? 'A good place for a new project.' : 'It only holds files.'}</p>
      </div>
    )
  } else {
    body = (
      <ul data-testid="browser-list" className="grid grid-cols-1 px-2 pb-2">
        <Group label="Repos" entries={listing.entries.filter((e) => e.is_git)} col={index} selected={selected} deepest={deepest} onGo={onGo} onNavigate={onNavigate} />
        <Group label="Folders" entries={listing.entries.filter((e) => !e.is_git)} col={index} selected={selected} deepest={deepest} onGo={onGo} onNavigate={onNavigate} />
      </ul>
    )
  }
  return (
    <section
      data-testid="folder-column"
      data-col={index}
      aria-label={title}
      aria-busy={busy || undefined}
      className={cn('flex h-full w-[248px] shrink-0 flex-col overflow-y-auto border-r', busy && 'opacity-70')}
    >
      <header className="flex items-center justify-between gap-2 px-3 pt-3 pb-1 text-xs tracking-wide text-muted-foreground uppercase">
        <span data-testid="column-title" className="min-w-0 truncate">{title}</span>
        {listing && !error && <span data-testid="column-count" className="shrink-0">{n} {n === 1 ? 'item' : 'items'}</span>}
      </header>
      {top && <div className="px-2 pb-1">{top}</div>}
      {body}
      {listing && !error && !showHidden && listing.hidden_count > 0 && (
        <p data-testid="hidden-count" className="px-3 pt-1 pb-3 text-xs text-muted-foreground">{listing.hidden_count} hidden</p>
      )}
    </section>
  )
}
