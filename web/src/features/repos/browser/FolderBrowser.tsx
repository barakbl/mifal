import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeftIcon, BanIcon, ChevronRightIcon, EllipsisIcon, FolderGit2Icon, FolderIcon, FolderPlusIcon, HomeIcon, LockIcon, SearchXIcon,
} from 'lucide-react'
import { Link } from 'react-router'
import { Hint } from '@/components/hint'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import type { FolderEntry, FolderListing, FolderVerdictKind } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { PathField } from '../PathField'
import { GithubMark } from '../GithubMark'
import { FolderVerdict } from './FolderVerdict'
import { NewFolderRow } from './NewFolderRow'
import { PROBLEM_COPY, problemOf } from './copy'
import { useFolderBrowser } from './useFolderBrowser'

const row = 'flex w-full min-w-0 items-center gap-2 rounded-lg px-2 text-left text-sm outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 min-h-10 pointer-coarse:min-h-11'

export function baseName(display: string): string {
  return display === '~' ? '~' : display.split('/').filter(Boolean).pop() ?? display
}

/** Breadcrumbs; a long path collapses its middle into one "…" button that opens them. */
export function Crumbs({ listing, onGo, homeIcon }: { listing: Pick<FolderListing, 'breadcrumbs'>; onGo: (p: string) => void; /** the first crumb is the home icon even when it is the only one */ homeIcon?: boolean }) {
  const [open, setOpen] = useState(false)
  const crumbs = listing.breadcrumbs
  const collapse = crumbs.length > 4 && !open
  const shown = collapse ? [crumbs[0], null, ...crumbs.slice(-2)] : crumbs
  const btn = 'inline-flex min-h-8 items-center rounded-md px-1.5 text-sm hover:bg-muted pointer-coarse:min-h-11'
  return (
    <nav aria-label="Folder path" data-testid="breadcrumbs" className="flex min-w-0 flex-wrap items-center gap-0.5">
      {shown.map((c, i) => {
        const last = c !== null && c.path === crumbs[crumbs.length - 1].path
        return (
          <span key={c?.path ?? 'more'} className={cn('flex min-w-0 items-center gap-0.5', last && 'max-w-full')}>
            {i > 0 && <ChevronRightIcon aria-hidden className="size-3.5 shrink-0 text-muted-foreground" />}
            {c === null ? (
              <button type="button" aria-label="Show the folders in between" aria-expanded={open} data-testid="crumbs-more" onClick={() => setOpen(true)} className={btn}>
                <EllipsisIcon aria-hidden className="size-4" />
              </button>
            ) : last && homeIcon && i === 0 ? (
              <HomeIcon aria-label={c.name} aria-current="page" className="mx-1.5 size-4" />
            ) : last ? (
              <Hint text={c.name} className="min-w-0"><span aria-current="page" className="min-w-0 max-w-[14rem] truncate px-1.5 text-sm font-medium">{c.name}</span></Hint>
            ) : (
              <button type="button" onClick={() => onGo(c.path)} className={btn}>{i === 0 ? <HomeIcon aria-label={c.name} className="size-4" /> : c.name}</button>
            )}
          </span>
        )
      })}
      {open && crumbs.length > 4 && (
        <button type="button" data-testid="crumbs-less" onClick={() => setOpen(false)} className={cn(btn, 'text-xs text-muted-foreground')}>Fewer</button>
      )}
    </nav>
  )
}

function EntryRow({ e, onGo, onNavigate }: { e: FolderEntry; onGo: (p: string) => void; onNavigate: () => void }) {
  return (
    <li className="flex min-w-0 items-center gap-1">
      <button type="button" data-testid="folder-entry" data-entry={e.name} onClick={() => onGo(e.path)} className={cn(row, 'flex-1')}>
        {e.is_git ? <FolderGit2Icon aria-hidden className="size-4 shrink-0 text-brand" /> : <FolderIcon aria-hidden className="size-4 shrink-0 text-muted-foreground" />}
        <span className="min-w-0 flex-1">
          <span className="block truncate font-mono text-[13px]">{e.name}</span>
          {e.github && (
            <span className="flex items-center gap-1 truncate text-xs text-muted-foreground"><GithubMark className="size-3 shrink-0" />{e.github}</span>
          )}
        </span>
        <ChevronRightIcon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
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

function Group({ label, entries, onGo, onNavigate }: { label: string; entries: FolderEntry[]; onGo: (p: string) => void; onNavigate: () => void }) {
  if (entries.length === 0) return null
  return (
    <li role="presentation" className="grid grid-cols-1">
      <h3 className="px-2 pt-2 pb-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</h3>
      <ul className="grid grid-cols-1">{entries.map((e) => <EntryRow key={e.path} e={e} onGo={onGo} onNavigate={onNavigate} />)}</ul>
    </li>
  )
}

export interface FolderBrowserProps {
  /** where to start (what is in the form's path field); empty = home */
  initialPath?: string
  /** back to the form, nothing chosen */
  onBack: () => void
  /** a folder was chosen: its `~/…` path */
  onChoose: (display: string) => void
  /** a link was followed (closes the dialog) */
  onNavigate: () => void
  onCreate?: (kind: FolderVerdictKind, path: string) => void
  onClone?: (path: string) => void
}

/** Server-backed folder browser: shortcuts, breadcrumbs, the folders of one folder, and what mifal can do with it. */
export function FolderBrowser({ initialPath = '', onBack, onChoose, onNavigate, onCreate, onClone }: FolderBrowserProps) {
  const b = useFolderBrowser(initialPath)
  const qc = useQueryClient()
  const [newFolder, setNewFolder] = useState(false)
  const [sheetOpen, setSheetOpen] = useState(true)
  const [bar, setBar] = useState(initialPath)
  const listRef = useRef<HTMLDivElement>(null)
  const shown = b.listing ?? b.stale
  const fixed = b.listing?.display
  useEffect(() => { if (fixed) setBar(fixed) }, [fixed])
  useEffect(() => { setNewFolder(false) }, [b.path])

  const problem = b.error ? PROBLEM_COPY[problemOf(b.error)] : null
  const problemKind = b.error ? problemOf(b.error) : null
  const listing = b.listing
  const go = (p: string) => { b.go(p) }
  const goBar = (e: React.FormEvent) => { e.preventDefault(); go(bar.trim()) }

  const onKeys = (e: React.KeyboardEvent) => {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
    const items = Array.from(listRef.current?.querySelectorAll<HTMLElement>('[data-testid="folder-entry"]') ?? [])
    const i = items.indexOf(document.activeElement as HTMLElement)
    if (i < 0) return
    e.preventDefault()
    items[Math.max(0, Math.min(items.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))]?.focus()
  }

  const repos = listing?.entries.filter((e) => e.is_git) ?? []
  const folders = listing?.entries.filter((e) => !e.is_git) ?? []
  const nameOfCurrent = listing ? baseName(listing.display) : baseName(bar || '~')

  let list: React.ReactNode
  if (problem) {
    const Icon = problemKind === 'unreadable' ? LockIcon : problemKind === 'not_found' ? SearchXIcon : BanIcon
    list = (
      <div role="alert" data-testid={`browser-${problemKind}`} className="grid grid-cols-1 gap-3 rounded-lg border border-status-warn/30 bg-status-warn/8 p-4">
        <p className="flex items-start gap-2 text-sm">
          <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-status-warn-text" />
          <span><b>{problem.title}.</b> {problem.body}</span>
        </p>
        <div><Button type="button" variant="outline" data-testid="browser-back-home" onClick={() => go('')} className="max-md:h-11">{problem.back}</Button></div>
        {problemKind === 'other' && <div><Button type="button" variant="ghost" onClick={b.retry} className="max-md:h-11">Retry</Button></div>}
      </div>
    )
  } else if (!listing) {
    list = (
      <div data-testid="browser-loading" aria-busy="true" className="grid grid-cols-1 gap-2">
        <span role="status" className="sr-only">Loading folder…</span>
        {[90, 60, 75].map((w) => <Skeleton key={w} className="h-9" style={{ width: `${w}%` }} />)}
        {b.slow && (
          <p data-testid="browser-slow" className="text-sm text-muted-foreground">
            Taking longer than usual. <Button type="button" variant="link" onClick={b.retry} className="h-auto p-0 pointer-coarse:min-h-11">Retry</Button>
          </p>
        )}
      </div>
    )
  } else if (listing.entries.length === 0) {
    list = (
      <p data-testid="browser-empty" className="rounded-lg border border-dashed p-4 text-sm text-muted-foreground">
        No folders in {nameOfCurrent}.{listing.hidden_count > 0 && ` ${listing.hidden_count} hidden.`}
      </p>
    )
  } else {
    list = (
      <ul data-testid="browser-list" className={cn('grid grid-cols-1', b.loading && 'opacity-60')}>
        <Group label="Repos" entries={repos} onGo={go} onNavigate={onNavigate} />
        <Group label="Folders" entries={folders} onGo={go} onNavigate={onNavigate} />
      </ul>
    )
  }

  const blocked = problem
    ? problemKind === 'outside_home' ? 'Pick a folder under ~ to choose it.' : 'mifal can’t read this folder, so it can’t be chosen.'
    : undefined

  return (
    <div data-testid="folder-browser" className="grid grid-cols-1 gap-3 md:grid-cols-[minmax(0,1fr)_17rem] md:gap-5">
      <div className="grid min-w-0 grid-cols-1 content-start gap-3">
        <div className="flex items-center gap-1">
          <Button type="button" variant="ghost" aria-label="Back to the form" data-testid="browser-back" onClick={onBack} className="size-10 shrink-0 pointer-coarse:size-11 md:size-9 md:pointer-coarse:size-11">
            <ArrowLeftIcon aria-hidden />
          </Button>
          <form onSubmit={goBar} className="flex min-w-0 flex-1 items-start gap-2">
            <div className="min-w-0 flex-1">
              <PathField id="browser-path" testId="browser-path" value={bar} onChange={setBar} placeholder="~" />
            </div>
            <Button type="submit" variant="outline" data-testid="browser-go" className="h-10 pointer-coarse:h-11 md:h-9 md:pointer-coarse:h-11">Go</Button>
          </form>
        </div>

        {shown && shown.shortcuts.length > 0 && (
          <div data-testid="shortcuts" className="-mx-1 flex gap-1.5 overflow-x-auto px-1 pb-0.5" aria-label="Shortcuts" role="group">
            {shown.shortcuts.map((s) => (
              <button
                key={`${s.kind}:${s.path}`}
                type="button"
                onClick={() => go(s.path)}
                className="inline-flex min-h-8 max-w-[14rem] shrink-0 items-center gap-1.5 rounded-full border px-3 text-sm hover:bg-muted pointer-coarse:min-h-11"
              >
                {s.kind === 'home' ? <HomeIcon aria-hidden className="size-3.5" /> : <FolderIcon aria-hidden className="size-3.5" />}
                <span className="truncate">{s.label}</span>
              </button>
            ))}
          </div>
        )}

        {shown && !problem && <Crumbs key={shown.path} listing={shown} onGo={go} />}

        {!problem && (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="flex cursor-pointer items-center gap-2 text-sm pointer-coarse:min-h-11">
              <input
                type="checkbox"
                data-testid="show-hidden"
                checked={b.showHidden}
                onChange={(e) => b.setShowHidden(e.target.checked)}
                className="size-4 accent-[var(--brand)]"
              />
              Show hidden
              {!b.showHidden && !!listing?.hidden_count && <span data-testid="hidden-count" className="text-xs text-muted-foreground">{listing.hidden_count} hidden</span>}
            </label>
            {listing && !newFolder && (
              <Button type="button" variant="outline" data-testid="new-folder-btn" onClick={() => setNewFolder(true)} className="max-md:h-11">
                <FolderPlusIcon aria-hidden />New folder
              </Button>
            )}
          </div>
        )}

        {newFolder && listing && (
          <NewFolderRow
            parent={listing.path}
            parentName={nameOfCurrent}
            onCancel={() => setNewFolder(false)}
            onCreated={(r) => { setNewFolder(false); void qc.invalidateQueries({ queryKey: ['fs'] }); go(r.path) }}
          />
        )}

        <div ref={listRef} onKeyDown={onKeys} className="min-h-24 md:max-h-80 md:overflow-y-auto">{list}</div>
      </div>

      <aside
        aria-label="Folder verdict"
        className="min-w-0 max-md:sticky max-md:bottom-0 max-md:-mx-4 max-md:-mb-4 max-md:rounded-t-2xl max-md:border-t max-md:bg-background max-md:p-4 max-md:shadow-[var(--shadow-card)] md:border-l md:pl-5"
      >
        <button
          type="button"
          data-testid="sheet-toggle"
          aria-expanded={sheetOpen}
          onClick={() => setSheetOpen((v) => !v)}
          className="flex min-h-11 w-full items-center justify-between gap-2 text-left text-sm font-medium md:hidden"
        >
          <span className="min-w-0 truncate">{nameOfCurrent}</span>
          <span className="shrink-0 text-xs text-muted-foreground">{sheetOpen ? 'Hide details' : 'Show details'}</span>
        </button>
        <div className={cn(!sheetOpen && 'max-md:hidden')}>
        <FolderVerdict
          name={nameOfCurrent}
          verdict={b.verdict}
          loading={b.loading || b.verdictLoading}
          failed={b.verdictError}
          blocked={blocked}
          onGo={go}
          onChoose={onChoose}
          onNavigate={onNavigate}
          onCreate={onCreate}
          onClone={onClone}
        />
        </div>
      </aside>
    </div>
  )
}
