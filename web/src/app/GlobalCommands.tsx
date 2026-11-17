import { useMemo } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ArrowRightIcon, FactoryIcon, HomeIcon, MoonIcon, PlusIcon } from 'lucide-react'
import { useLocation, useNavigate } from 'react-router'
import { useTheme } from '@/app/theme'
import { useRegisterCommands, type Command } from '@/app/commands'
import { openNewFactory } from '@/features/factories/NewFactoryDialog'
import { api, qk } from '@/lib/api/client'

/** Registers app-wide palette commands. Renders nothing. */
export function GlobalCommands() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const { resolvedTheme, setTheme } = useTheme()
  const { data } = useQuery({ queryKey: qk.factories, queryFn: api.listFactories })

  const cmds = useMemo<Command[]>(() => {
    const list: Command[] = [
      { id: 'nav.factories', title: 'Go to factories', group: 'Navigate', icon: HomeIcon, keywords: ['home', 'list'], run: () => navigate('/') },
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
    return list
  }, [data, navigate, pathname, resolvedTheme, setTheme])

  useRegisterCommands(cmds)
  return null
}
