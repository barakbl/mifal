import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  ArrowRightIcon, CircleDotIcon, FactoryIcon, KanbanSquareIcon, MoonIcon, PauseIcon, PlayIcon, PlusIcon, RefreshCwIcon,
  SettingsIcon,
} from 'lucide-react'
import { useLocation, useNavigate } from 'react-router'
import { useTheme } from '@/app/theme'
import { useCommandStore, useRegisterCommands, type Command } from '@/app/commands'
import { openNewFactory } from '@/features/factories/NewFactoryDialog'
import { usePauseResume, useRuntime, useSyncNow } from '@/hooks/use-runtime'
import { api, qk } from '@/lib/api/client'

const MAX_ISSUE_COMMANDS = 60

/** Registers app-wide palette commands. Renders nothing. */
export function GlobalCommands() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const { resolvedTheme, setTheme } = useTheme()
  const { data } = useQuery({ queryKey: qk.factories, queryFn: api.listFactories })
  const { data: runtime } = useRuntime()
  // Issue commands read the board, fetched only while the palette is open (other pages must not poll the board
  // just for this); a board already cached by the Board page is reused. Selected down to number+title so unrelated
  // updates don't re-register the commands.
  const paletteOpen = useCommandStore((s) => s.open)
  const { data: issues } = useQuery({
    queryKey: qk.board,
    queryFn: api.getBoard,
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
    const list: Command[] = [
      { id: 'nav.board', title: 'Go to Board', group: 'Navigate', icon: KanbanSquareIcon, keywords: ['home', 'issues', 'kanban'], run: () => navigate('/') },
      { id: 'nav.factories', title: 'Go to Factories', group: 'Navigate', icon: FactoryIcon, keywords: ['list'], run: () => navigate('/factories') },
      { id: 'nav.settings', title: 'Go to Settings', group: 'Navigate', icon: SettingsIcon, keywords: ['runtime', 'health', 'doctor', 'limits'], run: () => navigate('/settings') },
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
      {
        id: 'view.theme',
        title: 'Toggle theme',
        group: 'View',
        icon: MoonIcon,
        keywords: ['dark', 'light', 'appearance'],
        run: () => setTheme(resolvedTheme === 'dark' ? 'light' : 'dark'),
      },
    ]
    for (const f of data ?? []) {
      if (pathname === `/f/${f.name}`) continue
      list.push({
        id: `nav.open.${f.name}`,
        title: `Open factory: ${f.name}`,
        group: 'Navigate',
        icon: pathname.startsWith('/f/') ? ArrowRightIcon : FactoryIcon,
        keywords: ['switch', f.name],
        run: () => navigate(`/f/${encodeURIComponent(f.name)}`),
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
        run: () => navigate(`/?issue=${num}`),
      })
    }
    return list
  }, [data, issues, navigate, pathname, resolvedTheme, setTheme, paused, owned, syncNow, togglePause])

  useRegisterCommands(cmds)
  return null
}
