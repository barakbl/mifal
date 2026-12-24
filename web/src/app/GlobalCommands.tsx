import { useMemo, useRef } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  ArrowRightIcon, CircleDotIcon, FolderGit2Icon, KanbanSquareIcon, LayoutGridIcon, MoonIcon, PauseIcon, PencilIcon, PlayIcon,
  PlusIcon, PowerIcon, PowerOffIcon, RefreshCwIcon, ShieldCheckIcon,
} from 'lucide-react'
import { matchPath, useLocation, useNavigate } from 'react-router'
import { useTheme } from '@/app/theme'
import { useCommandStore, useRegisterCommands, type Command } from '@/app/commands'
import { MOD_LABEL } from '@/hooks/use-hotkey'
import { paletteNav } from '@/components/app-nav'
import { useLabOn } from '@/features/lab/toggle'
import { openRepoSwitcher } from '@/components/repo-switcher'
import { useAddRepoDialog } from '@/features/repos/AddRepoDialog'
import { requestDeactivate, useWorkflowActivation } from '@/features/workflows/activation'
import { isActive, useWorkflows } from '@/features/workflows/hooks'
import { openNewWorkflow } from '@/features/workflows/NewWorkflowDialog'
import { usePauseResume, useRuntime, useSyncNow } from '@/hooks/use-runtime'
import { api, qk } from '@/lib/api/client'
import { repoPageOf, repoPagePath, repoPath, useCurrentRepo, useOptionalRepoId, useRepos, workflowBoardPath, workflowEditorPath } from '@/lib/repo'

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
      // the global destinations (Dashboard outside a repo, Toggles, Skills, Global settings); a repo's own come from RepoCommands
      ...paletteNav(repoId).filter((n) => n.scope === 'global').map((n): Command => ({ id: n.id, title: n.title, group: 'Navigate', icon: n.icon, keywords: n.keywords, run: () => navigate(n.to) })),
      {
        id: 'view.theme',
        title: 'Toggle theme',
        group: 'View',
        icon: MoonIcon,
        keywords: ['dark', 'light', 'appearance'],
        run: () => setTheme(resolvedTheme === 'dark' ? 'light' : 'dark'),
      },
    ]
    // the page kind is kept when switching (board → board, workflows → workflows, settings → settings)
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
  const { data } = useWorkflows(repo)
  const { activate } = useWorkflowActivation(repo)
  // palette commands are registered once per change: they call the latest `activate` through a ref
  const activateRef = useRef(activate)
  activateRef.current = activate
  const { data: runtime } = useRuntime()
  const lab = useLabOn() === true
  // the workflow whose board is on screen (issue commands read that board)
  const boardWorkflow = matchPath('/r/:repo/w/:workflow', pathname)?.params.workflow ?? null
  // Issue commands read the open board, fetched only while the palette is open (other pages must not poll the board
  // just for this); a board already cached by the Board page is reused. Selected down to number+title so unrelated
  // updates don't re-register the commands.
  const paletteOpen = useCommandStore((s) => s.open)
  const { data: issues } = useQuery({
    queryKey: qk.workflowBoard(repo, boardWorkflow ?? ''),
    queryFn: () => api.getWorkflowBoard(repo, boardWorkflow!),
    enabled: paletteOpen && boardWorkflow != null,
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
    const inEditor = pathname.startsWith(repoPath(repo, '/workflows/'))
    const list: Command[] = [
      ...paletteNav(repo, lab).filter((n) => n.scope === 'repo').map((n): Command => ({ id: n.id, title: n.title, group: 'Navigate', icon: n.icon, keywords: n.keywords, run: () => navigate(n.to) })),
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
      { id: 'workflow.new', title: 'New workflow', group: 'Workflow', icon: PlusIcon, keywords: ['create', 'add'], run: () => openNewWorkflow() },
      { id: 'net.build', title: 'Build safety net', group: 'Safety net', icon: ShieldCheckIcon, keywords: ['tests', 'e2e', 'coverage', 'survey'], run: () => navigate(repoPath(repo, '/net')) },
    ]
    for (const w of data ?? []) {
      const { id, name } = w.meta
      const edit = workflowEditorPath(repo, id)
      if (isActive(w)) {
        const board = workflowBoardPath(repo, id)
        if (pathname !== board) {
          list.push({ id: `nav.board.${id}`, title: `Open board: ${name}`, group: 'Navigate', icon: KanbanSquareIcon, keywords: ['switch', 'workflow', id, name], run: () => navigate(board) })
        }
      }
      if (pathname !== edit) {
        list.push({ id: `nav.edit.${id}`, title: `Edit workflow: ${name}`, group: 'Navigate', icon: inEditor ? ArrowRightIcon : PencilIcon, keywords: ['editor', 'workflow', id, name], run: () => navigate(edit) })
      }
      if (isActive(w)) {
        list.push({ id: `workflow.deactivate.${id}`, title: `Deactivate workflow: ${name}`, group: 'Workflow', icon: PowerOffIcon, keywords: ['stop', 'drain', id, name], run: () => requestDeactivate(repo, w) })
      } else if (w.latest_version != null) {
        list.push({ id: `workflow.activate.${id}`, title: `Activate workflow: ${name} (v${w.latest_version})`, group: 'Workflow', icon: PowerIcon, keywords: ['start', 'enable', id, name], run: () => void activateRef.current(w) })
      }
    }
    for (const row of (issues ? issues.split('\u0001') : []).slice(0, MAX_ISSUE_COMMANDS)) {
      const [num, title] = row.split('\u0000')
      list.push({
        id: `issue.open.${num}`,
        title: `Open issue #${num}: ${title}`,
        group: 'Issues',
        icon: CircleDotIcon,
        keywords: [`#${num}`, num, 'issue', title],
        run: () => navigate(`${workflowBoardPath(repo, boardWorkflow!)}?issue=${num}`),
      })
    }
    return list
  }, [data, issues, boardWorkflow, lab, navigate, pathname, repo, paused, owned, syncNow, togglePause])

  useRegisterCommands(cmds)
  return null
}
