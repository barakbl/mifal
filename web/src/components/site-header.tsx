import { SearchIcon } from 'lucide-react'
import { Link } from 'react-router'
import { useCommandStore } from '@/app/commands'
import { AppNav } from '@/components/header-nav'
import { Logo, LogoMark } from '@/components/logo'
import { RepoSwitcher } from '@/components/repo-switcher'
import { RuntimePill } from '@/components/runtime-pill'
import { ThemeToggle } from '@/components/theme-toggle'
import { Button } from '@/components/ui/button'
import { Kbd } from '@/components/ui/kbd'
import { MOD_LABEL } from '@/hooks/use-hotkey'
import { useCurrentRepo, useOptionalRepoId } from '@/lib/repo'

/**
 * One width rule on every page (as wide as the board), and one row that never wraps: the nav takes the leftover width
 * and moves links into More when short, the repo switcher keeps a minimum width, the runtime pill shortens its text,
 * and the search box is an icon below xl.
 */
export function SiteHeader() {
  const setOpen = useCommandStore((s) => s.setOpen)
  const repo = useOptionalRepoId()
  const repoOk = useCurrentRepo()?.state === 'ok'
  return (
    <header className="sticky top-0 z-30 border-b bg-background/80 backdrop-blur-md supports-[backdrop-filter]:bg-background/70">
      <div className="mx-auto flex h-14 max-w-[100rem] flex-nowrap items-center gap-2 px-4 sm:px-6">
        <Link to="/" aria-label="mifal: all repos" className="-ml-1 shrink-0 rounded-md px-1 py-2 outline-offset-2">
          <Logo className="max-md:hidden" />
          <LogoMark className="md:hidden" />
        </Link>
        <RepoSwitcher className="max-w-[min(60vw,18rem)] md:ml-1 md:min-w-[9rem]" />
        <AppNav className="ml-3 max-md:hidden" />
        <div className="min-w-0 flex-1 md:hidden" />
        {repo && repoOk && <RuntimePill />}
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
          className="shrink-0 max-md:size-11 xl:hidden"
        >
          <SearchIcon className="size-4" />
        </Button>
        <ThemeToggle />
      </div>
    </header>
  )
}
