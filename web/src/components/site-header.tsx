import { MessagesSquareIcon, SearchIcon } from 'lucide-react'
import { Link, useLocation } from 'react-router'
import { useCommandStore } from '@/app/commands'
import { useLastRepo } from '@/components/app-nav'
import { AppNav } from '@/components/header-nav'
import { Logo, LogoMark } from '@/components/logo'
import { useLabOn } from '@/features/lab/toggle'
import { RepoSwitcher } from '@/components/repo-switcher'
import { RuntimePill } from '@/components/runtime-pill'
import { ThemeToggle } from '@/components/theme-toggle'
import { Button } from '@/components/ui/button'
import { QuickAddButton } from '@/features/ideas/QuickAddDialog'
import { Kbd } from '@/components/ui/kbd'
import { MOD_LABEL } from '@/hooks/use-hotkey'
import { repoPath, useCurrentRepo, useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'

/**
 * One width rule on every page (as wide as the board), and one row that never wraps: the nav takes the leftover width
 * and moves links into More when short, the repo switcher shrinks and truncates its name on a phone, the search icon is hidden on a phone (the More sheet's Search item opens the palette), the runtime pill shortens its text,
 * and the search box is an icon below xl.
 */
export function SiteHeader() {
  const setOpen = useCommandStore((s) => s.setOpen)
  const repo = useOptionalRepoId()
  const current = useCurrentRepo()
  const repoOk = current?.state === 'ok'
  const slug = current?.github ?? current?.name ?? repo
  const { pathname } = useLocation()
  // the logo opens the Ideas page: of this repo, or of the last one while outside a repo (none yet: all repos)
  const lastRepo = useLastRepo()
  const ideasRepo = repo ?? lastRepo
  // with the Lab on, the logo opens the Attention page (the Inbox), where its entries wait (#1424)
  const labOn = useLabOn() === true
  const dailyPath = repo ? repoPath(repo, '/daily') : null
  const onDaily = dailyPath != null && (pathname === dailyPath || pathname.startsWith(`${dailyPath}/`))
  return (
    <header className="sticky top-0 z-30 -ml-(--safe-left) -mr-(--safe-right) border-b pt-(--safe-top) pr-(--safe-right) pl-(--safe-left) bg-background/80 backdrop-blur-md supports-[backdrop-filter]:bg-background/70">
      <div className="mx-auto flex h-14 max-w-[100rem] flex-nowrap items-center gap-2 px-4 sm:px-6">
        <Link
          to={labOn ? '/inbox' : ideasRepo ? repoPath(ideasRepo, '/ideas') : '/'}
          data-action={labOn ? 'home' : 'nav'}
          aria-label={labOn ? 'mifal: Inbox' : ideasRepo ? 'mifal: Ideas' : 'mifal: all repos'}
          className="-ml-1 flex shrink-0 items-center rounded-md px-1 py-2 outline-offset-2"
        >
          <Logo className="max-md:hidden" />
          <LogoMark className="md:hidden" />
        </Link>
        <RepoSwitcher className="max-w-[min(60vw,18rem)] max-md:min-w-0 md:ml-1 md:min-w-[9rem]" />
        {repo && repoOk && (
          <Link
            id="crumb-repo"
            data-testid="crumb-repo"
            to={repoPath(repo, '/daily')}
            aria-label={`Daily: ${slug}`}
            aria-current={onDaily ? 'page' : undefined}
            className={cn(
              'inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md px-2 text-sm outline-offset-2 hover:bg-muted hover:text-foreground max-md:justify-center',
              onDaily ? 'bg-muted font-medium text-foreground' : 'text-muted-foreground',
            )}
          >
            <MessagesSquareIcon className="size-4 shrink-0 md:hidden" />
            <span className="max-w-[10rem] truncate max-md:sr-only">{slug}</span>
          </Link>
        )}
        <AppNav className="ml-3 max-md:hidden" />
        <div className="min-w-0 flex-1 md:hidden" />
        {repo && repoOk && <div className="shrink-0 max-md:hidden"><RuntimePill /></div>}
        <Button
          variant="outline"
          data-testid="command-palette-trigger"
          aria-label="Open command palette"
          aria-keyshortcuts="Control+K Meta+K"
          onClick={() => setOpen(true)}
          className="hidden h-8 w-48 shrink-0 justify-start gap-2 px-2.5 font-normal text-muted-foreground xl:inline-flex"
        >
          <SearchIcon className="size-3.5" />
          <span className="flex-1 text-left">Search or run…</span>
          <Kbd>{MOD_LABEL}K</Kbd>
        </Button>
        <Button
          variant="ghost"
          size="icon"
          aria-label="Open command palette"
          onClick={() => setOpen(true)}
          className="shrink-0 max-md:hidden xl:hidden"
        >
          <SearchIcon className="size-4" />
        </Button>
        {repo && repoOk && <QuickAddButton />}
        <ThemeToggle />
      </div>
    </header>
  )
}
