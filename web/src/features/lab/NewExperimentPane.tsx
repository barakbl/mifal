import { forwardRef } from 'react'
import { BackToList, PANE, PANE_TITLE } from './ExperimentPane'

/**
 * The wizard's address (`/lab/new`). The wizard (#1423) fills this pane; until then it says what a draft is and shows the two commands
 * that make one today.
 */
export const NewExperimentPane = forwardRef<HTMLHeadingElement, { repo: string }>(function NewExperimentPane({ repo }, titleRef) {
  return (
    <div className={PANE} data-testid="lab-new">
      <BackToList repo={repo} />
      <h2 ref={titleRef} tabIndex={-1} className={PANE_TITLE}>New experiment</h2>
      <p className="mt-3 text-muted-foreground">This makes a draft. It runs only after you approve it.</p>
      <p className="mt-6 text-sm text-muted-foreground">Until the step-by-step form arrives, write a draft from the command line:</p>
      <pre className="mt-2 overflow-x-auto rounded-lg bg-muted p-3 font-mono text-sm"><code>{'mifal lab new --template > experiment.yaml\nmifal lab new --file experiment.yaml'}</code></pre>
    </div>
  )
})
