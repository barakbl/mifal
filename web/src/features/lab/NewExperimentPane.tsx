import { forwardRef } from 'react'
import { Link, useSearchParams } from 'react-router'
import { Skeleton } from '@/components/ui/skeleton'
import { HttpError } from '@/lib/api/client'
import { repoPath } from '@/lib/repo'
import { ErrorBox } from './ErrorBox'
import { BackToList, PANE, PANE_TITLE } from './ExperimentPane'
import { useExperiment } from './hooks'
import { Wizard } from './Wizard'
import { fromDraft, repeatOf } from './wizardRules'

/**
 * The wizard's address (`/lab/new`, #1423). With `?edit=N` ("Edit draft", #1419) it reads draft N first and opens the wizard prefilled;
 * a draft the form cannot show without losing something keeps the command-line text, and an experiment that is not a draft any more
 * says so and links to it.
 */
export const NewExperimentPane = forwardRef<HTMLHeadingElement, { repo: string }>(function NewExperimentPane({ repo }, titleRef) {
  const [params] = useSearchParams()
  const asked = params.get('edit') ?? ''
  const edit = /^\d+$/.test(asked) ? Number(asked) : null
  const repeat = params.get('repeat')
  if (edit === null && repeat !== null) return <RepeatPane key={repeat} repo={repo} asked={repeat} titleRef={titleRef} />
  if (edit === null) return <Wizard repo={repo} edit={null} draft={null} titleRef={titleRef} />
  return <EditPane key={edit} repo={repo} edit={edit} titleRef={titleRef} />
})

/** A Trial that ended (#1422): its plan can be repeated. Anything else says why it cannot. */
const ENDED = ['counted', 'decided', 'stopped']

/**
 * `/lab/new?repeat=N` ("Repeat on other tickets", R62): reads experiment N and opens the wizard filled in from it. Nothing is made here:
 * a draft is written only by "Save draft". An experiment that has not ended, or whose plan the form cannot show, says so.
 */
function RepeatPane({ repo, asked, titleRef }: { repo: string; asked: string; titleRef: React.Ref<HTMLHeadingElement> }) {
  const n = /^\d+$/.test(asked) ? Number(asked) : null
  const q = useExperiment(repo, asked, undefined)
  const shell = (children: React.ReactNode, title = `Repeat experiment ${asked}`) => (
    <div className={PANE} data-testid="lab-new">
      <BackToList repo={repo} />
      <h2 ref={titleRef} tabIndex={-1} className={PANE_TITLE}>{title}</h2>
      {children}
    </div>
  )
  const open = (
    <Link className="font-medium text-foreground underline underline-offset-4" to={repoPath(repo, `/lab/${asked}`)}>Open experiment {asked}</Link>
  )
  if (n === null) return shell(<p className="mt-3 text-muted-foreground">There is no experiment {asked}.</p>, `There is no experiment ${asked}`)
  if (q.isPending) {
    return shell(
      <div aria-busy="true" aria-label="Loading the experiment" data-testid="lab-edit-loading" className="mt-6 grid gap-3"><Skeleton className="h-4 w-2/3" /><Skeleton className="h-24 w-full" /><Skeleton className="h-4 w-1/2" /></div>,
    )
  }
  if (q.isError && !q.data) {
    if (q.error instanceof HttpError && q.error.status === 404) return shell(<p className="mt-3 text-muted-foreground">There is no experiment {n}.</p>, `There is no experiment ${n}`)
    return shell(<ErrorBox className="mt-6" title="The experiment could not be read." message={q.error.message} onRetry={() => void q.refetch()} retrying={q.isFetching} />)
  }
  const source = q.data!
  if (!ENDED.includes(source.state)) {
    return shell(<p className="mt-3 text-muted-foreground">Experiment {n} has not ended yet, so there is nothing to repeat. {open}</p>)
  }
  const repeat = repeatOf(source)
  if (repeat === null) {
    return shell(
      <>
        <p className="mt-3 text-muted-foreground">The step-by-step form cannot show the plan of experiment {n} without losing part of it. Make a new version of it from the command line:</p>
        <pre className="mt-2 overflow-x-auto rounded-lg bg-muted p-3 font-mono text-sm"><code>{`mifal lab edit ${n} --new-version`}</code></pre>
      </>,
    )
  }
  return <Wizard repo={repo} edit={null} draft={null} repeat={repeat} titleRef={titleRef} />
}

function EditPane({ repo, edit, titleRef }: { repo: string; edit: number; titleRef: React.Ref<HTMLHeadingElement> }) {
  const q = useExperiment(repo, String(edit), undefined, true)
  const shell = (children: React.ReactNode, title = `Edit the draft of experiment ${edit}`) => (
    <div className={PANE} data-testid="lab-new">
      <BackToList repo={repo} />
      <h2 ref={titleRef} tabIndex={-1} className={PANE_TITLE}>{title}</h2>
      {children}
    </div>
  )
  if (q.isPending || (q.isFetching && !q.isFetchedAfterMount)) { // an older cached copy of the draft is not shown: the wizard compares its kept text with the draft as it is now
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
