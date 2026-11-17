import { SearchIcon } from 'lucide-react'
import { Link } from 'react-router'
import { useCommandStore } from '@/app/commands'
import { Logo } from '@/components/logo'
import { ThemeToggle } from '@/components/theme-toggle'
import { Button } from '@/components/ui/button'
import { Kbd } from '@/components/ui/kbd'
import { MOD_LABEL } from '@/hooks/use-hotkey'

export function SiteHeader() {
  const setOpen = useCommandStore((s) => s.setOpen)
  return (
    <header className="sticky top-0 z-30 border-b bg-background/80 backdrop-blur-md supports-[backdrop-filter]:bg-background/70">
      <div className="mx-auto flex h-14 max-w-6xl items-center gap-2 px-4 sm:px-6">
        <Link to="/" aria-label="mifal home" className="-ml-1 rounded-md px-1 py-2 outline-offset-2">
          <Logo />
        </Link>
        <div className="flex-1" />
        <Button
          variant="outline"
          data-testid="command-palette-trigger"
          aria-label="Open command palette"
          aria-keyshortcuts="Control+K Meta+K"
          onClick={() => setOpen(true)}
          className="hidden h-8 w-56 justify-start gap-2 px-2.5 font-normal text-muted-foreground md:inline-flex"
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
          className="max-md:size-11 md:hidden"
        >
          <SearchIcon className="size-4" />
        </Button>
        <ThemeToggle />
      </div>
    </header>
  )
}
