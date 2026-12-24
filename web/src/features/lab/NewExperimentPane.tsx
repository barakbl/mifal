import { forwardRef } from 'react'
import { Link, useSearchParams } from 'react-router'
import { Skeleton } from '@/components/ui/skeleton'
import { HttpError } from '@/lib/api/client'
import { repoPath } from '@/lib/repo'
import { ErrorBox } from './ErrorBox'
import { BackToList, PANE, PANE_TITLE } from './ExperimentPane'
import { useExperiment } from './hooks'
import { Wizard } from './Wizard'
import { fromDraft } from './wizardRules'

/**
 * The wizard's address (`/lab/new`, #1423). With `?edit=N` ("Edit draft", #1419) it reads draft N first and opens the wizard prefilled;
 * a draft the form cannot show without losing something keeps the command-line text, and an experiment that is not a draft any more
 * says so and links to it.
 */
export const NewExperimentPane = forwardRef<HTMLHeadingElement, { repo: string }>(function NewExperimentPane({ repo }, titleRef) {
  const [params] = useSearchParams()
  const asked = params.get('edit') ?? ''
  const edit = /^\d+$/.test(asked) ? Number(asked) : null
  if (edit === null) return <Wizard repo={repo} edit={null} draft={null} titleRef={titleRef} />
  return <EditPane key={edit} repo={repo} edit={edit} titleRef={titleRef} />
})

function EditPane({ repo, edit, titleRef }: { repo: string; edit: number; titleRef: React.Ref<HTMLHeadingElement> }) {
  const q = useExperiment(repo, String(edit), undefined)
  const shell = (children: React.ReactNode, title = `Edit the draft of experiment ${edit}`) => (
    <div className={PANE} data-testid="lab-new">
      <BackToList repo={repo} />
      <h2 ref={titleRef} tabIndex={-1} className={PANE_TITLE}>{title}</h2>
      {children}
    </div>
  )
  if (q.isPending) {
    return shell(
      <div aria-busy="true" aria-label="Loading the draft" data-testid="lab-edit-loading" className="mt-6 grid gap-3"><Skeleton className="h-4 w-2/3" /><Skeleton className="h-24 w-full" /><Skeleton className="h-4 w-1/2" /></div>,
    )
  }
  if (q.isError && !q.data) {
    if (q.error instanceof HttpError && q.error.status === 404) return shell(<p className="mt-3 text-muted-foreground">There is no experiment {edit}.</p>, `There is no experiment ${edit}`)
    return shell(<ErrorBox className="mt-6" title="The draft could not be read." message={q.error.message} onRetry={() => void q.refetch()} retrying={q.isFetching} />)
  }
  const draft = q.data!
  if (draft.state !== 'draft') {
    return shell(
      <p className="mt-3 text-muted-foreground">
        Experiment {edit} is not a draft any more, so its plan is fixed. <Link className="font-medium text-foreground underline underline-offset-4" to={repoPath(repo, `/lab/${edit}`)}>Open experiment {edit}</Link>
      </p>,
    )
  }
  if (fromDraft(draft) === null) {
    return shell(
      <>
        <p className="mt-3 text-muted-foreground">The step-by-step form cannot show this draft without losing part of its plan. Change it from the command line:</p>
        <pre className="mt-2 overflow-x-auto rounded-lg bg-muted p-3 font-mono text-sm"><code>{`mifal lab edit ${edit} --file experiment.yaml`}</code></pre>
      </>,
    )
  }
  return <Wizard repo={repo} edit={edit} draft={draft} titleRef={titleRef} />
}
