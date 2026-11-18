import { useMemo } from 'react'
import { defaultFilter } from 'cmdk'
import { CheckIcon, ChevronsUpDownIcon, LayoutGridIcon, PlusIcon, TriangleAlertIcon } from 'lucide-react'
import { useLocation, useNavigate } from 'react-router'
import { create } from 'zustand'
import { RepoStatusDot, repoStatus } from '@/components/repo-status'
import {
  Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList, CommandSeparator,
} from '@/components/ui/command'
import { Drawer, DrawerContent, DrawerDescription, DrawerTitle } from '@/components/ui/drawer'
import { Kbd, KbdGroup } from '@/components/ui/kbd'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { useAddRepoDialog } from '@/features/repos/AddRepoDialog'
import { MOD_LABEL, useHotkey } from '@/hooks/use-hotkey'
import { useIsMobile } from '@/hooks/use-mobile'
import type { RepoSummary } from '@/lib/api/types'
import { repoPageOf, repoPagePath, useCurrentRepo, useOptionalRepoId, useRepos } from '@/lib/repo'
import { cn } from '@/lib/utils'

/** Open state lives in a store so the ⌘⇧K hotkey (and the command palette) can open whichever switcher is mounted. */
export const useRepoSwitcher = create<{ open: boolean; setOpen: (open: boolean) => void }>((set) => ({
  open: false,
  setOpen: (open) => set({ open }),
}))

const ALL_VALUE = '__all__'
const ADD_VALUE = '__add__'

/** Rank by name/id first, then owner/repo, then path; non-matches are hidden. */
function filter(value: string, search: string, keywords?: string[]) {
  if (value === ALL_VALUE || value === ADD_VALUE) return 1
  const q = search.trim().toLowerCase()
  if (!q) return 1
  const [name = '', id = '', github = '', path = ''] = (keywords ?? []).map((k) => k.toLowerCase())
  if (name.startsWith(q) || id.startsWith(q)) return 1
  if (name.includes(q) || id.includes(q)) return 0.9
  if (github.includes(q)) return 0.8
  if (path.includes(q)) return 0.6
  return defaultFilter(value, search, keywords) * 0.4
}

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
        <span className="truncate font-mono text-[11px] text-muted-foreground" title={repo.path}>{repo.path}</span>
        {repo.github && <span className="truncate font-mono text-xs text-muted-foreground sm:hidden">{repo.github}</span>}
      </span>
      {missing ? (
        <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-muted px-1.5 py-0.5 text-[11px] font-medium text-muted-foreground">
          <TriangleAlertIcon className="size-3" aria-hidden /> Missing
        </span>
      ) : (
        status.kind === 'running' && (
          <span className="shrink-0 rounded-full bg-status-ok/12 px-1.5 py-0.5 text-[11px] font-medium text-status-ok tabular-nums" data-testid="repo-running-count">
            {status.label}
          </span>
        )
      )}
      {current && <CheckIcon className="size-4 shrink-0" aria-label="Current repo" />}
    </>
  )
}

function SwitcherBody({ repos, currentId, onPick, onAll, onAdd }: {
  repos: RepoSummary[]
  currentId: string | null
  onPick: (id: string) => void
  onAll: () => void
  onAdd: () => void
}) {
  return (
    <Command filter={filter} className="rounded-none! bg-transparent p-0" loop>
      <CommandInput placeholder="Search repos…" aria-label="Search repos" data-testid="repo-switcher-input" autoFocus />
      <CommandList className="max-h-[min(22rem,60dvh)] max-md:max-h-none max-md:flex-1" aria-label="Repos">
        <CommandEmpty>No repo matches.</CommandEmpty>
        {repos.length > 0 && (
          <CommandGroup>
            {repos.map((r) => (
              <CommandItem
                key={r.id}
                value={r.id}
                keywords={[r.name, r.id, r.github ?? '', r.path]}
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
        <CommandSeparator alwaysRender />
        <CommandGroup>
          <CommandItem value={ALL_VALUE} forceMount onSelect={onAll} data-testid="repo-switcher-all" className="py-2 max-md:min-h-11 [&>svg:last-child]:hidden">
            <LayoutGridIcon className="text-muted-foreground" /> All repos
          </CommandItem>
          <CommandItem value={ADD_VALUE} forceMount onSelect={onAdd} data-testid="repo-switcher-add" className="py-2 max-md:min-h-11 [&>svg:last-child]:hidden">
            <PlusIcon className="text-muted-foreground" /> Add repo…
          </CommandItem>
        </CommandGroup>
      </CommandList>
    </Command>
  )
}

/** Top-left repo combobox: current repo (or "All repos"), search, switch, add. ⌘⇧K opens it. */
export function RepoSwitcher({ className }: { className?: string }) {
  const open = useRepoSwitcher((s) => s.open)
  const setOpen = useRepoSwitcher((s) => s.setOpen)
  const isMobile = useIsMobile()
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
      <span className="flex min-w-0 flex-col items-start text-left leading-tight">
        <span className="max-w-[9rem] truncate text-sm font-medium sm:max-w-[12rem]">{label}</span>
        {sub && <span className="max-w-[12rem] truncate font-mono text-[11px] text-muted-foreground max-md:hidden">{sub}</span>}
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
    'aria-label': `Switch repo. Current: ${label}`,
    'aria-keyshortcuts': 'Control+Shift+K Meta+Shift+K',
  } as const

  const body = (
    <SwitcherBody repos={repos} currentId={repoId} onPick={pick} onAll={all} onAdd={add} />
  )

  if (isMobile) {
    return (
      <>
        <button type="button" {...triggerProps} aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(true)} className={triggerCls}>
          {triggerContent}
        </button>
        <Drawer open={open} onOpenChange={setOpen} showSwipeHandle>
          <DrawerContent className="h-[calc(100dvh-1.5rem)]! pb-[env(safe-area-inset-bottom)]">
            <DrawerTitle className="px-4 pt-1 pb-2 text-base font-semibold">Switch repo</DrawerTitle>
            <DrawerDescription className="sr-only">Search your repos, switch to one, or add a new repo</DrawerDescription>
            <div className="flex min-h-0 flex-1 flex-col px-2">{body}</div>
          </DrawerContent>
        </Drawer>
      </>
    )
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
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

