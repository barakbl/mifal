import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  ArrowRightIcon, CircleDotIcon, FactoryIcon, FolderGit2Icon, KanbanSquareIcon, LayoutGridIcon, MoonIcon, PauseIcon, PlayIcon,
  PlusIcon, RefreshCwIcon, SettingsIcon, SlidersHorizontalIcon,
} from 'lucide-react'
import { useLocation, useNavigate } from 'react-router'
import { useTheme } from '@/app/theme'
import { useCommandStore, useRegisterCommands, type Command } from '@/app/commands'
import { MOD_LABEL } from '@/hooks/use-hotkey'
import { openRepoSwitcher } from '@/components/repo-switcher'
import { useAddRepoDialog } from '@/features/repos/AddRepoDialog'
import { openNewFactory } from '@/features/factories/NewFactoryDialog'
import { usePauseResume, useRuntime, useSyncNow } from '@/hooks/use-runtime'
import { api, qk } from '@/lib/api/client'
import { repoPageOf, repoPagePath, repoPath, useCurrentRepo, useOptionalRepoId, useRepos } from '@/lib/repo'

const MAX_ISSUE_COMMANDS = 60

/** Registers app-wide palette commands (repos, theme) and, inside a repo, that repo's commands. Renders nothing. */
export function GlobalCommands() {
  const repo = useOptionalRepoId()
  // only for a repo that is registered and usable (an unknown or missing repo has nothing to act on)
  const usable = useCurrentRepo()?.state === 'ok'
  return (
    <>
      <AppCommands />
      {repo && usable && <RepoCommands key={repo} repo={repo} />}
    </>
  )
}

function AppCommands() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const repoId = useOptionalRepoId()
  const { resolvedTheme, setTheme } = useTheme()
  const { data } = useRepos()
  const repos = data?.repos

  const cmds = useMemo<Command[]>(() => {
    const list: Command[] = [
      {
        id: 'repos.all', title: 'All repos', group: 'Repos', icon: LayoutGridIcon,
        keywords: ['overview', 'home', 'list'], run: () => navigate('/'),
      },
      {
        id: 'repos.add', title: 'Add repo…', group: 'Repos', icon: PlusIcon,
        keywords: ['register', 'new', 'repository', 'folder'], run: () => useAddRepoDialog.getState().open(),
      },
      {
        id: 'repos.switcher', title: 'Switch repo…', group: 'Repos', icon: FolderGit2Icon,
        keywords: ['change', 'repository'], shortcut: [MOD_LABEL, '⇧', 'K'], run: () => openRepoSwitcher(),
      },
      {
        id: 'nav.global-settings', title: 'Global settings', group: 'Navigate', icon: SlidersHorizontalIcon,
        keywords: ['defaults', 'limits', 'machine', 'health', 'repos', 'port'], run: () => navigate('/settings'),
      },
      {
        id: 'view.theme',
        title: 'Toggle theme',
        group: 'View',
        icon: MoonIcon,
        keywords: ['dark', 'light', 'appearance'],
        run: () => setTheme(resolvedTheme === 'dark' ? 'light' : 'dark'),
      },
    ]
    // the page kind is kept when switching (board → board, factories → factories, settings → settings)
    const page = repoId ? repoPageOf(pathname) : 'board'
    for (const r of repos ?? []) {
      if (r.id === repoId) continue
      list.push({
        id: `repos.switch.${r.id}`,
        title: `Switch to ${r.name}`,
        group: 'Repos',
        icon: ArrowRightIcon,
        keywords: [r.id, r.name, r.github ?? '', r.path].filter(Boolean),
        run: () => navigate(repoPagePath(r.id, page)),
      })
    }
    return list
  }, [navigate, pathname, repoId, repos, resolvedTheme, setTheme])

  useRegisterCommands(cmds)
  return null
}

function RepoCommands({ repo }: { repo: string }) {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const { data } = useQuery({ queryKey: qk.factories(repo), queryFn: () => api.listFactories(repo) })
  const { data: runtime } = useRuntime()
  // Issue commands read the board, fetched only while the palette is open (other pages must not poll the board
  // just for this); a board already cached by the Board page is reused. Selected down to number+title so unrelated
  // updates don't re-register the commands.
  const paletteOpen = useCommandStore((s) => s.open)
  const { data: issues } = useQuery({
    queryKey: qk.board(repo),
    queryFn: () => api.getBoard(repo),
    enabled: paletteOpen,
    select: (b) => [...b.cards].sort((x, y) => y.number - x.number).map((c) => `${c.number}\u0000${c.title}`).join('\u0001'),
    staleTime: 30_000,
  })
  const sync = useSyncNow()
  const pauseResume = usePauseResume()
  const paused = runtime?.state === 'paused'
  const owned = runtime?.state === 'running' || runtime?.state === 'paused'
  const { mutate: syncNow } = sync
  const { mutate: togglePause } = pauseResume

  const cmds = useMemo<Command[]>(() => {
    const inEditor = pathname.startsWith(repoPath(repo, '/f/'))
    const list: Command[] = [
      { id: 'nav.board', title: 'Go to Board', group: 'Navigate', icon: KanbanSquareIcon, keywords: ['home', 'issues', 'kanban'], run: () => navigate(repoPath(repo)) },
      { id: 'nav.factories', title: 'Go to Factories', group: 'Navigate', icon: FactoryIcon, keywords: ['list'], run: () => navigate(repoPath(repo, '/factories')) },
      { id: 'nav.settings', title: 'Go to Settings', group: 'Navigate', icon: SettingsIcon, keywords: ['runtime', 'health', 'doctor', 'limits', 'repo settings'], run: () => navigate(repoPath(repo, '/settings')) },
      { id: 'runtime.sync', title: 'Sync now', group: 'Runtime', icon: RefreshCwIcon, keywords: ['github', 'refresh', 'issues'], run: () => syncNow() },
      {
        id: 'runtime.pause',
        title: paused ? 'Resume runtime' : 'Pause runtime',
        group: 'Runtime',
        icon: paused ? PlayIcon : PauseIcon,
        keywords: ['stop', 'start', 'queue'],
        disabled: !owned,
        run: () => togglePause(!paused),
      },
      { id: 'factory.new', title: 'New factory', group: 'Factory', icon: PlusIcon, keywords: ['create'], run: () => openNewFactory() },
    ]
    for (const f of data ?? []) {
      const path = repoPath(repo, `/f/${encodeURIComponent(f.name)}`)
      if (pathname === path) continue
      list.push({
        id: `nav.open.${f.name}`,
        title: `Open factory: ${f.name}`,
        group: 'Navigate',
        icon: inEditor ? ArrowRightIcon : FactoryIcon,
        keywords: ['switch', f.name],
        run: () => navigate(path),
      })
    }
    for (const row of (issues ? issues.split('\u0001') : []).slice(0, MAX_ISSUE_COMMANDS)) {
      const [num, title] = row.split('\u0000')
      list.push({
        id: `issue.open.${num}`,
        title: `Open issue #${num}: ${title}`,
        group: 'Issues',
        icon: CircleDotIcon,
        keywords: [`#${num}`, num, 'issue', title],
        run: () => navigate(`${repoPath(repo)}?issue=${num}`),
      })
    }
    return list
  }, [data, issues, navigate, pathname, repo, paused, owned, syncNow, togglePause])

  useRegisterCommands(cmds)
  return null
}
