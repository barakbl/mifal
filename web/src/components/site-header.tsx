import { SearchIcon } from 'lucide-react'
import { Link } from 'react-router'
import { useCommandStore } from '@/app/commands'
import { AppNav } from '@/components/app-nav'
import { Logo } from '@/components/logo'
import { RuntimePill } from '@/components/runtime-pill'
import { ThemeToggle } from '@/components/theme-toggle'
import { Button } from '@/components/ui/button'
import { Kbd } from '@/components/ui/kbd'
import { MOD_LABEL } from '@/hooks/use-hotkey'
import { cn } from '@/lib/utils'

/** `wide` removes the max-width so the board can use the full viewport. */
export function SiteHeader({ wide = false }: { wide?: boolean }) {
  const setOpen = useCommandStore((s) => s.setOpen)
  return (
    <header className="sticky top-0 z-30 border-b bg-background/80 backdrop-blur-md supports-[backdrop-filter]:bg-background/70">
      <div className={cn('mx-auto flex h-14 items-center gap-2 px-4 sm:px-6', wide ? 'max-w-none' : 'max-w-6xl')}>
        <Link to="/" aria-label="mifal home" className="-ml-1 rounded-md px-1 py-2 outline-offset-2">
          <Logo />
        </Link>
        <AppNav className="ml-4 max-md:hidden" />
        <div className="flex-1" />
        <RuntimePill />
        <Button
          variant="outline"
          data-testid="command-palette-trigger"
          aria-label="Open command palette"
          aria-keyshortcuts="Control+K Meta+K"
          onClick={() => setOpen(true)}
          className="hidden h-8 w-48 justify-start gap-2 px-2.5 font-normal text-muted-foreground lg:inline-flex"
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
          className="max-md:size-11 lg:hidden"
        >
          <SearchIcon className="size-4" />
        </Button>
        <ThemeToggle />
      </div>
    </header>
  )
}
