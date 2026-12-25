import { Hint } from '@/components/hint'
import { useEffect, useMemo, useState } from 'react'
import { CheckIcon, ChevronsUpDownIcon, LayoutGridIcon, PlusIcon, TriangleAlertIcon } from 'lucide-react'
import { useLocation, useNavigate } from 'react-router'
import { create } from 'zustand'
import { RepoStatusDot, repoStatus } from '@/components/repo-status'
import {
  Command, CommandGroup, CommandInput, CommandItem, CommandList, CommandSeparator,
} from '@/components/ui/command'
import { Drawer, DrawerContent, DrawerDescription, DrawerTitle } from '@/components/ui/drawer'
import { Kbd, KbdGroup } from '@/components/ui/kbd'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { useAddRepoDialog } from '@/features/repos/AddRepoDialog'
import { tildify } from '@/features/repos/lib'
import { WorkflowCountChips } from '@/features/workflows/WorkflowCountChips'
import { MOD_LABEL, useHotkey } from '@/hooks/use-hotkey'
import { useIsMobile, useAutoFocus } from '@/hooks/use-mobile'
import type { RepoSummary } from '@/lib/api/types'
import { repoPageOf, repoPagePath, useCurrentRepo, useOptionalRepoId, useRepos } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useDismiss } from '@/components/ui/use-dismiss'

/** Open state lives in a store so the ⌘⇧K hotkey (and the command palette) can open whichever switcher is mounted. */
export const useRepoSwitcher = create<{
  open: boolean
  setOpen: (open: boolean) => void
  /** kept here, not in the popup: a page swap (loading → board) remounts the header and with it the switcher */
  search: string
  setSearch: (search: string) => void
  /** Enter was pressed before the repo list arrived */
  enterPending: boolean
  setEnterPending: (v: boolean) => void
}>((set, get) => ({
  open: false,
  setOpen: (open) => set(open && !get().open ? { open, search: '', enterPending: false } : { open }),
  search: '',
  setSearch: (search) => set({ search }),
  enterPending: false,
  setEnterPending: (enterPending) => set({ enterPending }),
}))

const ALL_VALUE = '__all__'
const ADD_VALUE = '__add__'

/**
 * Rank by name/id first, then owner/repo, then a path segment; everything else is hidden (no fuzzy matching: it
 * matched letters scattered across the whole path). The footer items ("All repos", "Add repo…") rank last while a
 * query is typed, so Enter picks the top repo match.
 */
export function filter(value: string, search: string, keywords?: string[]) {
  const q = search.trim().toLowerCase()
  if (value === ALL_VALUE || value === ADD_VALUE) return q ? 0.01 : 1
  if (!q) return 1
  const [name = '', id = '', github = '', path = ''] = (keywords ?? []).map((k) => k.toLowerCase())
  if (name.startsWith(q) || id.startsWith(q)) return 1
  if (name.includes(q) || id.includes(q)) return 0.9
  if (github.includes(q)) return 0.8
  if (q.includes('/') ? path.includes(q) : path.split('/').some((seg) => seg.startsWith(q))) return 0.6
  return 0
}

const keywordsOf = (r: RepoSummary) => [r.name, r.id, r.github ?? '', r.path]

function RepoRow({ repo, current }: { repo: RepoSummary; current: boolean }) {
  const status = repoStatus(repo)
  const missing = repo.state !== 'ok'
  return (
    <>
      <RepoStatusDot repo={repo} className="mt-1.5 self-start" />
      <span className={cn('flex min-w-0 flex-1 flex-col', missing && 'opacity-70')}>
        <span className="flex min-w-0 items-baseline gap-2">
          <span className="truncate font-medium">{repo.name}</span>
          {repo.github && <span className="truncate font-mono text-xs text-muted-foreground max-sm:hidden">{repo.github}</span>}
        </span>
        <Hint text={repo.path} focusable={false}><span className="truncate font-mono text-[11px] text-muted-foreground">{tildify(repo.path)}</span></Hint>
        {repo.github && <span className="truncate font-mono text-xs text-muted-foreground sm:hidden">{repo.github}</span>}
        {!missing && repo.workflows.length > 0 && <WorkflowCountChips repo={repo.id} workflows={repo.workflows} max={3} className="mt-1" />}
      </span>
      {missing ? (
        <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-muted px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground">
          <TriangleAlertIcon className="size-3" aria-hidden /> Missing
        </span>
      ) : (
        status.kind === 'running' && (
          <span className="shrink-0 rounded-full bg-status-ok/12 px-1.5 py-0.5 text-[11px] font-medium text-status-ok-text tabular-nums" data-testid="repo-running-count">
            {status.label}
          </span>
        )
      )}
      {current && <CheckIcon className="size-4 shrink-0" aria-label="Current repo" />}
    </>
  )
}

function SwitcherBody({ repos, loading, currentId, onPick, onAll, onAdd }: {
  repos: RepoSummary[]
  /** the repo list is still loading: nothing is highlighted, and an Enter waits for it */
  loading: boolean
  currentId: string | null
  onPick: (id: string) => void
  onAll: () => void
  onAdd: () => void
}) {
  const autoFocusOk = useAutoFocus()
  const search = useRepoSwitcher((st) => st.search)
  const setSearch = useRepoSwitcher((st) => st.setSearch)
  // We filter and order the list ourselves (`shouldFilter={false}`) and control the highlighted item: cmdk's own
  // sort moves DOM nodes behind React's back, and with live repo updates re-rendering the list the footer items
  // could end up first, so Enter picked "All repos" instead of the match.
  const shown = useMemo(() => {
    if (!search.trim()) return repos
    const scored = repos.map((r, i) => ({ r, i, s: filter(r.id, search, keywordsOf(r)) })).filter((x) => x.s > 0)
    return scored.sort((a, b) => b.s - a.s || a.i - b.i).map((x) => x.r)
  }, [repos, search])
  // The highlight follows the top match (derived, so it is right even when the repos arrive after typing); a
  // highlight the user moved (arrows, hover) sticks while it stays visible and the query is unchanged.
  const [moved, setMoved] = useState<{ search: string; value: string } | null>(null)
  const visible = new Set([...shown.map((r) => r.id), ALL_VALUE, ADD_VALUE])
  const top = loading
    ? ''
    : search.trim() ? (shown[0]?.id ?? ALL_VALUE) : (shown.find((r) => r.id === currentId)?.id ?? shown[0]?.id ?? ALL_VALUE)
  const value = moved && moved.search === search && visible.has(moved.value) ? moved.value : top
  const onSearch = (q: string) => { setSearch(q); setMoved(null) }
  // cmdk also reports its own "select the first item" here; that is the top match (or "All repos" while the list is
  // still loading), never a user choice, so it must not pin the highlight
  const setValue = (v: string) => setMoved(v === top ? null : { search, value: v })
  // Enter typed before the list arrived (type-ahead right after opening): switch to the top match once it is here
  const enterPending = useRepoSwitcher((st) => st.enterPending)
  const setEnterPending = useRepoSwitcher((st) => st.setEnterPending)
  useEffect(() => {
    if (!enterPending || loading) return
    setEnterPending(false)
    if (shown[0] && search.trim()) onPick(shown[0].id)
  }, [enterPending, loading, shown, search, onPick])
  const noMatch = !loading && search.trim() !== '' && shown.length === 0
  return (
    <Command
      shouldFilter={false}
      value={value}
      onValueChange={setValue}
      onKeyDown={(e) => { if (loading && e.key === 'Enter') { e.preventDefault(); setEnterPending(true) } }}
      className="rounded-none! bg-transparent p-0"
      loop
    >
      <CommandInput placeholder="Search repos…" aria-label="Search repos" data-testid="repo-switcher-input" autoFocus={autoFocusOk} value={search} onValueChange={onSearch} />
      <CommandList className="max-h-[min(22rem,60dvh)] max-md:max-h-none max-md:flex-1" aria-label="Repos">
        {loading && <p role="status" aria-busy="true" data-testid="repo-switcher-loading" className="py-6 text-center text-sm text-muted-foreground">Loading repos…</p>}
        {noMatch && <p role="status" data-testid="repo-switcher-empty" className="py-6 text-center text-sm">No repo matches.</p>}
        {shown.length > 0 && (
          <CommandGroup>
            {shown.map((r) => (
              <CommandItem
                key={r.id}
                value={r.id}
                keywords={keywordsOf(r)}
                data-checked={r.id === currentId}
                data-testid={`repo-option-${r.id}`}
                onSelect={() => onPick(r.id)}
                className="items-start gap-2.5 py-2 max-md:min-h-14 [&>svg:last-child]:hidden"
              >
                <RepoRow repo={r} current={r.id === currentId} />
              </CommandItem>
            ))}
          </CommandGroup>
        )}
        {/* hidden while loading: cmdk would highlight them (its internal pick ignores our controlled value), and an
            early Enter would open the overview instead of waiting for the repos */}
        {!loading && (
          <>
          <CommandSeparator alwaysRender />
          <CommandGroup>
            <CommandItem value={ALL_VALUE} onSelect={onAll} data-testid="repo-switcher-all" className="py-2 max-md:min-h-11 [&>svg:last-child]:hidden">
              <LayoutGridIcon className="text-muted-foreground" /> All repos
            </CommandItem>
            <CommandItem value={ADD_VALUE} onSelect={onAdd} data-testid="repo-switcher-add" className="py-2 max-md:min-h-11 [&>svg:last-child]:hidden">
              <PlusIcon className="text-muted-foreground" /> Add repo…
            </CommandItem>
          </CommandGroup>
          </>
        )}
      </CommandList>
    </Command>
  )
}

/** Top-left repo combobox: current repo (or "All repos"), search, switch, add. ⌘⇧K opens it. */
export function RepoSwitcher({ className }: { className?: string }) {
  const open = useRepoSwitcher((s) => s.open)
  const setOpen = useRepoSwitcher((s) => s.setOpen)
  const isMobile = useIsMobile()
  // a fold, an unfold or a turn closes the switcher (a popover whose trigger is hidden, or the phone's drawer)
  const dismissed = useDismiss({ open, onOpenChange: (o: boolean) => setOpen(o) })
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const repoId = useOptionalRepoId()
  const current = useCurrentRepo()
  const { data, isPending } = useRepos()
  const repos = useMemo(() => data?.repos ?? [], [data])

  useHotkey('mod+shift+k', () => setOpen(!useRepoSwitcher.getState().open), { allowInInput: true })

  const close = () => setOpen(false)
  const pick = (id: string) => {
    close()
    if (id === repoId) return
    navigate(repoPagePath(id, repoId ? repoPageOf(pathname) : 'board'))
  }
  const all = () => { close(); navigate('/') }
  const add = () => {
    close()
    // let the popover/sheet release focus before the dialog takes it
    setTimeout(() => useAddRepoDialog.getState().open(), 0)
  }

  const label = repoId ? (current?.name ?? repoId) : 'All repos'
  const sub = repoId ? current?.github : null
  const loadingCurrent = repoId != null && isPending

  const triggerContent = loadingCurrent ? (
    <Skeleton className="h-4 w-24" />
  ) : (
    <>
      {current ? <RepoStatusDot repo={current} /> : <LayoutGridIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden />}
      {/* stretch (not items-start) so the labels can shrink and truncate when the header is tight */}
      <span className="flex min-w-0 flex-1 flex-col text-left leading-tight">
        <span className="truncate text-sm font-medium">{label}</span>
        {sub && <span className="truncate font-mono text-[11px] text-muted-foreground max-md:hidden">{sub}</span>}
      </span>
      <ChevronsUpDownIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
    </>
  )
  const triggerCls = cn(
    'inline-flex h-9 min-w-0 items-center gap-2 rounded-lg border bg-background px-2.5 outline-none transition-colors hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50 aria-expanded:bg-muted max-md:h-11',
    className,
  )
  const triggerProps = {
    'data-testid': 'repo-switcher',
    title: label,
    'aria-label': `Switch repo. Current: ${label}`,
    'aria-keyshortcuts': 'Control+Shift+K Meta+Shift+K',
  } as const

  const body = (
    <SwitcherBody repos={repos} loading={isPending} currentId={repoId} onPick={pick} onAll={all} onAdd={add} />
  )

  if (isMobile) {
    return (
      <>
        <button type="button" {...triggerProps} aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(true)} className={triggerCls}>
          {triggerContent}
        </button>
        <Drawer open={dismissed.open} onOpenChange={dismissed.onOpenChange} showSwipeHandle>
          <DrawerContent className="h-[calc(var(--vvh,100dvh)-1.5rem)]! data-[swipe-direction=down]:bottom-[var(--kb-inset,0px)]! pb-[var(--safe-bottom)]">
            <DrawerTitle className="px-4 pt-1 pb-2 text-base font-semibold">Switch repo</DrawerTitle>
            <DrawerDescription className="sr-only">Search your repos, switch to one, or add a new repo</DrawerDescription>
            <div className="flex min-h-0 flex-1 flex-col px-2">{body}</div>
          </DrawerContent>
        </Drawer>
      </>
    )
  }

  return (
    <Popover open={dismissed.open} onOpenChange={dismissed.onOpenChange}>
      <PopoverTrigger {...triggerProps} render={<button type="button" className={triggerCls} />}>
        {triggerContent}
      </PopoverTrigger>
      <PopoverContent align="start" sideOffset={6} className="w-[min(26rem,calc(100vw-1.5rem))] gap-0 p-1" data-testid="repo-switcher-popup">
        {body}
        <div className="flex items-center justify-between border-t px-2.5 py-1.5 text-[11px] text-muted-foreground">
          <span>Use ↑ ↓ to move, Enter to switch</span>
          <KbdGroup><Kbd>{MOD_LABEL}</Kbd><Kbd>⇧</Kbd><Kbd>K</Kbd></KbdGroup>
        </div>
      </PopoverContent>
    </Popover>
  )
}

/** Open the switcher from elsewhere (e.g. the command palette). */
export function openRepoSwitcher() {
  useRepoSwitcher.getState().setOpen(true)
}

