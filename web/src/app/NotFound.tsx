import { Link } from 'react-router'
import { FactoryGlyph } from '@/components/factory-glyph'
import { SiteHeader } from '@/components/site-header'
import { buttonVariants } from '@/components/ui/button'
import { cn } from '@/lib/utils'

export default function NotFound() {
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto flex max-w-md flex-col items-center px-6 py-24 text-center">
        <FactoryGlyph className="mb-6 max-w-full opacity-80" />
        <h1 className="text-xl font-semibold tracking-tight">Page not found</h1>
        <p className="mt-1.5 text-sm text-muted-foreground">That address doesn’t lead anywhere in mifal.</p>
        <Link to="/" className={cn(buttonVariants(), 'mt-6 max-md:h-11')}>Back to factories</Link>
      </main>
    </div>
  )
}
