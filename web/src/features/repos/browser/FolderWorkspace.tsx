import type { ReactNode } from 'react'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { FolderIcon, FolderPlusIcon, HomeIcon, XIcon } from 'lucide-react'
import { Hint } from '@/components/hint'
import { Button } from '@/components/ui/button'
import { DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Switch } from '@/components/ui/switch'
import { qk } from '@/lib/api/client'
import type { Crumb, FolderVerdictKind } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { PathField } from '../PathField'
import { problemOf } from './copy'
import { FolderColumn } from './FolderColumn'
import { Crumbs } from './FolderBrowser'
import { FolderPanel } from './FolderPanel'
import { NewFolderRow } from './NewFolderRow'
import { nameOfPath, planColumns, useAncestorListings } from './useColumns'
import { useFolderBrowser } from './useFolderBrowser'
import type { FolderListing } from '@/lib/api/types'

export interface FolderWorkspaceProps {
  /** where to start (what the path field held); empty = home */
  initialPath?: string
  onClose: () => void
  /** a link was followed (closes the dialog) */
  onNavigate: () => void
  onCreate?: (kind: FolderVerdictKind, path: string) => void
  onClone?: (path: string) => void
  /** a step (new repo form, review, clone, progress, kickoff) that takes the place of the folder verdict on the right */
  panel?: ReactNode
  /** a column or shortcut was used while a panel was open */
  onLeavePanel?: () => void
  /** the panel's job or prompt belongs to this folder: columns, shortcuts and crumbs stay where they are */
  lockColumns?: boolean
}

const chip = 'inline-flex min-h-8 max-w-[12rem] shrink-0 items-center gap-1.5 rounded-full border px-3 text-sm hover:bg-muted'

/**
 * Add repo on desktop: the path field and shortcuts on top, one column per folder level, and what mifal can do with the
 * selected folder on the right. Keys: ↑↓ move in a column, → or Enter open the next column, ← go back one.
 */
export function FolderWorkspace({ initialPath = '', onClose, onNavigate, onCreate, onClone, panel, onLeavePanel, lockColumns }: FolderWorkspaceProps) {
  const b = useFolderBrowser(initialPath)
  const qc = useQueryClient()
  const [newFolder, setNewFolder] = useState(false)
  const [bar, setBar] = useState(initialPath)
  const [lastGood, setLastGood] = useState<FolderListing | null>(null)
  const scroller = useRef<HTMLDivElement>(null)
  /** the column the focus moves into once it has loaded (after → or Enter) */
  const pendingFocus = useRef<number | null>(null)
  /** the person is typing in the address bar: a listing that arrives meanwhile must not overwrite it */
  const typing = useRef(false)

  const fixed = b.listing?.display
  useEffect(() => { if (fixed && !typing.current) setBar(fixed) }, [fixed])
  useEffect(() => { if (b.listing) setLastGood(b.listing) }, [b.listing])
  // the selected folder becomes a column on the left once the next one opens: file its listing under its own path, so
  // that column keeps its entries (and the focus in them) instead of flashing a loading state
  useEffect(() => {
    if (b.listing) qc.setQueryData(qk.fsBrowse(b.listing.path, b.showHidden), b.listing)
  }, [b.listing, b.showHidden, qc])
  useEffect(() => { setNewFolder(false) }, [b.path])

  const plan = planColumns({ path: b.path, listing: b.listing, stale: b.stale, error: b.error, lastGood })
  const { tail } = plan
  const ancestors = useAncestorListings(plan.ancestors, b.showHidden)
  const go = (p: string) => { if (lockColumns) return; typing.current = false; if (panel) onLeavePanel?.(); b.go(p) }
  const goBar = (e: React.FormEvent) => { e.preventDefault(); go(bar.trim()) }
  const levels = ancestors.length + 1

  // keep the deepest column in view
  useLayoutEffect(() => {
    const el = scroller.current
    if (el) el.scrollLeft = el.scrollWidth
  }, [levels, tail.kind])

  // after → or Enter: focus the first entry of the column that just opened
  const tailPath = tail.kind === 'listing' ? tail.listing.path : null
  useEffect(() => {
    if (pendingFocus.current === null || !tailPath) return
    const first = scroller.current?.querySelector<HTMLElement>(`[data-testid="folder-entry"][data-col="${pendingFocus.current}"]`)
    pendingFocus.current = null
    first?.focus()
  }, [tailPath, levels])

  const colEntries = (col: number) => Array.from(scroller.current?.querySelectorAll<HTMLElement>(`[data-testid="folder-entry"][data-col="${col}"]`) ?? [])
  const onKeys = (e: React.KeyboardEvent) => {
    const el = e.target as HTMLElement
    if (el.dataset.testid !== 'folder-entry') return
    const col = Number(el.dataset.col)
    const items = colEntries(col)
    const i = items.indexOf(el)
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      items[Math.max(0, Math.min(items.length - 1, i + (e.key === 'ArrowDown' ? 1 : -1)))]?.focus()
    } else if (e.key === 'ArrowRight') {
      e.preventDefault()
      pendingFocus.current = col + 1
      el.click()
    } else if (e.key === 'Enter') {
      pendingFocus.current = col + 1 // the native click follows
    } else if (e.key === 'ArrowLeft' && col > 0) {
      e.preventDefault()
      const parent = ancestors[col - 1]
      if (!parent) return
      colEntries(col - 1).find((x) => x.dataset.path === parent.selected)?.focus()
      if (tailPath !== parent.selected) go(parent.selected)
    }
  }

  const crumbs: Crumb[] = [
    ...ancestors.map((a) => a.crumb),
    ...(tail.kind === 'listing' ? tail.listing.breadcrumbs.slice(-1) : tail.kind === 'error' && tail.problem === 'outside_home' ? [] : [{ name: tail.name, path: tail.path }]),
  ]
  const shortcuts = (b.listing ?? b.stale ?? lastGood)?.shortcuts ?? []
  const here = tail.kind === 'listing' ? tail.listing : null
  const folderName = tail.kind === 'listing' ? (tail.listing.breadcrumbs.length === 1 ? 'Home' : tail.listing.breadcrumbs.at(-1)!.name) : tail.name
  const parentOf = ancestors.at(-1)
  // New folder goes into the open folder; when that one is refused or unreadable, into the folder above it
  const parentListing = tail.kind === 'error' && parentOf?.listing ? parentOf.listing : null
  const target = here ? { path: here.path, name: folderName } : parentListing ? { path: parentListing.path, name: parentOf!.crumb.name } : null

  return (
    <div data-testid="add-repo-workspace" className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center gap-4 px-4 py-3">
        <DialogTitle className="shrink-0 text-lg font-semibold">Add repo</DialogTitle>
        <DialogDescription className="sr-only">Browse the folders under your home folder, then add a repo, create a project or clone one.</DialogDescription>
        <form onSubmit={goBar} className="min-w-0 flex-1">
          <PathField id="add-repo-path" testId="add-repo-path" value={bar} onChange={(v) => { typing.current = true; setBar(v) }} placeholder="~" onPick={(v) => go(v)} invalid={tail.kind === 'error' && tail.problem === 'outside_home'} />
        </form>
        <Button type="button" variant="ghost" size="icon" aria-label="Close" data-testid="add-repo-close" onClick={onClose} className="shrink-0 pointer-coarse:size-11">
          <XIcon aria-hidden />
        </Button>
      </div>

      <div className="flex items-center justify-between gap-4 border-b px-4 pb-2">
        <div inert={lockColumns || undefined} className={cn('min-w-[12rem] flex-1', lockColumns && 'opacity-70')}>
          <Crumbs key={tail.kind === 'listing' ? tail.listing.path : tail.path} listing={{ breadcrumbs: crumbs }} onGo={go} homeIcon />
        </div>
        <div className="flex min-w-0 items-center gap-1.5">
          <div data-testid="shortcuts" role="group" aria-label="Shortcuts" inert={lockColumns || undefined} className={cn('flex min-w-0 items-center gap-1.5 overflow-x-auto', lockColumns && 'opacity-70')}>
            {shortcuts.map((s) => (
              <button
                key={`${s.kind}:${s.path}`}
                type="button"
                onClick={() => go(s.path)}
                aria-current={here?.path === s.path || undefined}
                className={cn(chip, 'pointer-coarse:min-h-11', here?.path === s.path && 'border-brand/40 bg-brand/10')}
              >
                {s.kind === 'home' ? <HomeIcon aria-hidden className="size-3.5" /> : <FolderIcon aria-hidden className="size-3.5" />}
                <span className="truncate">{s.label}</span>
              </button>
            ))}
          </div>
          <label className="mx-2 flex cursor-pointer items-center gap-2 text-sm pointer-coarse:min-h-11">
            <Switch data-testid="show-hidden" aria-label="Show hidden" checked={b.showHidden} onCheckedChange={(v) => b.setShowHidden(v)} />
            Show hidden
          </label>
          <Hint text={target ? '' : tail.kind === 'loading' ? 'Wait for the folder to load' : 'Pick a folder under ~ first'}>
            <Button type="button" variant="outline" data-testid="new-folder-btn" disabled={!target} onClick={() => setNewFolder(true)} className="shrink-0 pointer-coarse:h-11">
              <FolderPlusIcon aria-hidden />New folder
            </Button>
          </Hint>
        </div>
      </div>

      <div className="flex min-h-0 flex-1">
        <div ref={scroller} data-testid="folder-columns" role="group" aria-label="Folders" data-locked={lockColumns || undefined} inert={lockColumns || undefined} onKeyDown={onKeys} className={cn('flex min-w-0 flex-1 overflow-x-auto', lockColumns && 'opacity-70')}>
          {ancestors.map((a, i) => (
            <FolderColumn
              key={a.crumb.path}
              index={i}
              title={i === 0 ? 'Home' : a.crumb.name}
              listing={a.listing}
              loading={a.loading}
              error={a.error ? { problem: problemOf(a.error), back: { label: 'Back to ~', path: '' } } : undefined}
              selected={a.selected}
              deepest={i === ancestors.length - 1}
              showHidden={b.showHidden}
              busy={plan.busy}
              onGo={go}
              onNavigate={onNavigate}
            />
          ))}
          <FolderColumn
            key={tail.kind === 'listing' ? tail.listing.path : tail.path}
            index={ancestors.length}
            title={ancestors.length === 0 ? 'Home' : tail.kind === 'error' && tail.problem === 'outside_home' ? '' : tail.kind === 'listing' ? tail.listing.breadcrumbs.at(-1)!.name : tail.name || nameOfPath(tail.path)}
            listing={here ?? undefined}
            loading={tail.kind === 'loading'}
            error={tail.kind === 'error'
              ? { problem: tail.problem, back: tail.problem === 'outside_home' || !parentOf ? { label: 'Back to ~', path: '' } : { label: `Back to ${parentOf.crumb.name}`, path: parentOf.crumb.path } }
              : undefined}
            selected=""
            deepest={false}
            showHidden={b.showHidden}
            noFolders={b.verdict && here && b.verdict.path === here.path && b.verdict.verdict !== 'empty' ? 'files' : 'empty'}
            busy={plan.busy && tail.kind === 'listing'}
            top={newFolder && target
              ? (
                <NewFolderRow
                  parent={target.path}
                  parentName={target.name}
                  onCancel={() => setNewFolder(false)}
                  onCreated={(r) => { setNewFolder(false); void qc.invalidateQueries({ queryKey: ['fs'] }); go(r.path) }}
                />
              )
              : undefined}
            onGo={go}
            onNavigate={onNavigate}
            onRetry={b.retry}
          />
        </div>
        {panel ?? <FolderPanel
          tail={tail}
          verdict={b.verdict}
          verdictLoading={b.loading || b.verdictLoading}
          verdictFailed={b.verdictError}
          onGo={go}
          onNavigate={onNavigate}
          onClose={onClose}
          onCreate={onCreate}
          onClone={onClone}
          onNewFolder={() => setNewFolder(true)}
        />}
      </div>
    </div>
  )
}
