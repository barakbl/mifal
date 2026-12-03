import { Link } from 'react-router'
import { WorkflowGlyph } from '@/components/workflow-glyph'
import { SiteHeader } from '@/components/site-header'
import { buttonVariants } from '@/components/ui/button'
import { repoPath, useOptionalRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { usePageTitle } from '@/hooks/use-page-title'

export default function NotFound() {
  usePageTitle(['Not found'])
  const repo = useOptionalRepoId()
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto flex max-w-md flex-col items-center px-6 py-24 text-center">
        <WorkflowGlyph className="mb-6 max-w-full opacity-80" />
        <h1 className="text-xl font-semibold tracking-tight">Page not found</h1>
        <p className="mt-1.5 text-sm text-muted-foreground">That address doesn’t lead anywhere in mifal.</p>
        <div className="mt-6 flex w-full flex-col gap-2 sm:w-auto sm:flex-row">
          <Link to="/" className={cn(buttonVariants(), 'max-md:h-11')}>Go home</Link>
          {repo && <Link to={repoPath(repo)} className={cn(buttonVariants({ variant: 'outline' }), 'max-md:h-11')}>Board</Link>}
        </div>
      </main>
    </div>
  )
}
