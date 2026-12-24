import { Link } from 'react-router'
import { SiteHeader } from '@/components/site-header'
import { LAB_TOGGLE } from './toggle'

/** The Lab's address while its toggle is off: one page, no panes, and how to turn it on (R42, R73). */
export function LabOff() {
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-[50rem] px-4 py-8 sm:px-6" data-testid="lab-off">
        <h1 className="text-xl font-semibold tracking-tight">The Lab is turned off</h1>
        <p className="mt-3 text-muted-foreground">The Lab runs small experiments on the Planner and tells you which setting works better. It never spends money without your approval.</p>
        <h2 className="mt-5 font-semibold">To turn it on</h2>
        <ol className="mt-2 grid list-decimal gap-1.5 pl-6">
          <li>Open <Link to="/toggles" className="font-medium underline underline-offset-4">Toggles</Link>.</li>
          <li>Turn on <code className="rounded bg-muted px-1 py-0.5 font-mono text-sm">{LAB_TOGGLE}</code>.</li>
          <li>Come back to this page. Lab then appears in the menu.</li>
        </ol>
      </main>
    </div>
  )
}
