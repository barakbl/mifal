import { useRef, useState, type MutableRefObject } from 'react'
import { useNavigate } from 'react-router'
import { AlertTriangleIcon, ChevronDownIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { api } from '@/lib/api/client'
import type { Idea, IdeaTriagePreview, IdeaTriageQuestion, IdeaTriageResult, IdeaTriageTicket } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useCreateTriage, useTriagePreview } from '../hooks'
import { QuestionCard } from './QuestionCard'
import { ResultView } from './ResultView'
import { TicketCards } from './TicketCards'
import { asking, blocker, githubMessage, kept, previewBody, toRequest, type Mode } from './lib'

interface Props {
  idea: Idea
  open: boolean
  onOpenChange: (open: boolean) => void
  /** `owner/name` of the repo, for the intro line and the ticket links */
  slug?: string
}

/** Move to Triage: the issue(s) the brief becomes, shown before anything is sent. A wide modal on desktop, a full-screen
 *  sheet on a phone; the body scrolls, the header and the footer stay. */
export function TriageDialog({ idea, open, onOpenChange, slug }: Props) {
  // Escape or a click outside must not close the dialog while Create is in flight: the person would miss the result
  const pending = useRef(false)
  return (
    <Dialog open={open} onOpenChange={(o) => { if (o || !pending.current) onOpenChange(o) }}>
      <DialogContent
        data-testid="triage-dialog"
        className={cn(
          'flex max-h-[90dvh] flex-col gap-0 overflow-hidden p-0 sm:max-w-[1120px]',
          'max-md:top-0 max-md:left-0 max-md:h-dvh max-md:max-h-none max-md:w-full max-md:max-w-none max-md:translate-x-0 max-md:translate-y-0 max-md:rounded-none',
        )}
      >
        <header className="flex flex-col gap-1 border-b px-4 py-3 pr-14">
          <DialogTitle className="text-base font-semibold">Move to Triage</DialogTitle>
          <DialogDescription className="max-md:text-xs">
            GitHub issues{slug ? ` in ${slug}` : ''} from the brief, with images attached and a link back to the idea. Nothing leaves mifal until you click Create.
          </DialogDescription>
        </header>
        {open && <Loader idea={idea} slug={slug} pending={pending} onClose={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}

type Pending = MutableRefObject<boolean>

function Loader({ idea, slug, pending, onClose }: { idea: Idea; slug?: string; pending: Pending; onClose: () => void }) {
  const preview = useTriagePreview(idea.id, false)
  if (preview.isLoading) {
    return <div className="flex-1 space-y-3 p-4" aria-busy="true" aria-label="Preparing the issue"><Skeleton className="h-11 w-full" /><Skeleton className="h-40 w-full" /></div>
  }
  if (!preview.data) {
    return (
      <>
        <p role="alert" data-testid="triage-load-error" className="flex-1 p-4 text-sm text-destructive">Could not prepare the issue: {preview.error?.message ?? 'no answer'}</p>
        <footer className="flex justify-end gap-2 border-t p-3">
          <Button type="button" variant="outline" className="h-11" onClick={onClose}>Close</Button>
          <Button type="button" className="h-11" onClick={() => void preview.refetch()}>Try again</Button>
        </footer>
      </>
    )
  }
  return <Form idea={idea} slug={slug} pending={pending} preview={preview.data} onClose={onClose} />
}

function Form({ idea, slug, preview, pending, onClose }: { idea: Idea; slug?: string; preview: IdeaTriagePreview; pending: Pending; onClose: () => void }) {
  const repo = useRepoId()
  const navigate = useNavigate()
  const create = useCreateTriage(idea.id)
  const [mode, setMode] = useState<Mode>('one')
  const [one, setOne] = useState<IdeaTriageTicket>(preview.one)
  const [edited, setEdited] = useState<IdeaTriageTicket[] | null>(null)
  const [questions, setQuestions] = useState<IdeaTriageQuestion[]>(preview.questions)
  const [qOpen, setQOpen] = useState(false) // the questions start closed (#1304 D20); the heading says how many there are
  const [tab, setTab] = useState<'write' | 'preview'>('write')
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<IdeaTriageResult | null>(null)
  const split = useTriagePreview(idea.id, true, mode === 'several')
  const several = edited ?? split.data?.several ?? []
  const tickets = mode === 'one' ? [one] : several
  // A local address is a dead link for whoever reads the issue on GitHub, so it is left out then (the server words it)
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(window.location.hostname)
  const ideaUrl = local ? '' : `${window.location.origin}${repoPath(repo, `/ideas/${idea.id}`)}`
  const problem = mode === 'several' && several.length === 0 ? 'The split is not ready.' : blocker(tickets, questions)
  const setQuestion = (i: number, next: IdeaTriageQuestion) => setQuestions(questions.map((q, j) => (j === i ? next : q)))

  const submit = () => {
    setError(null)
    pending.current = true
    create.mutate(toRequest(mode, tickets, questions, ideaUrl), {
      onSuccess: setResult,
      onError: (e) => { setError(e.message); setQOpen(false) },
      onSettled: () => { pending.current = false },
    })
  }

  if (result) {
    return (
      <>
        <div className="min-h-0 flex-1 overflow-y-auto p-4"><ResultView result={result} slug={slug} /></div>
        <footer className="flex flex-wrap justify-end gap-2 border-t p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
          <Button type="button" variant="outline" className="h-11 max-md:flex-1" onClick={onClose}>Back to the idea</Button>
          <Button type="button" className="h-11 max-md:flex-1" onClick={() => navigate(`/triage?repo=${encodeURIComponent(repo)}`)}>Open Triage</Button>
        </footer>
      </>
    )
  }

  const label = create.isPending ? 'Creating…' : error ? 'Try again' : tickets.length > 1 ? `Create ${tickets.length} issues` : 'Create issue'
  return (
    <>
      <div data-testid="triage-body" className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-4">
        {error && (
          <div role="alert" data-testid="triage-error" className="flex items-start gap-3 rounded-xl border border-red-300 bg-red-50 p-3 text-sm dark:border-red-900/60 dark:bg-red-950/30">
            <AlertTriangleIcon className="mt-0.5 size-5 shrink-0 text-red-600" aria-hidden />
            <div className="min-w-0">
              <p className="font-semibold">GitHub failed</p>
              <p className="break-words">{githubMessage(error)}</p>
              <p className="text-muted-foreground">Nothing was created; the brief is unchanged.</p>
            </div>
          </div>
        )}

        <div role="radiogroup" aria-label="How many tickets" className="grid grid-cols-2 gap-1 rounded-xl bg-muted p-1">
          {([['one', 'One ticket'], ['several', split.data?.several.length ? `Several tickets (${split.data.several.length})` : 'Several tickets']] as const).map(([id, text]) => (
            <button key={id} type="button" role="radio" aria-checked={mode === id} onClick={() => setMode(id)} className={cn('min-h-11 rounded-lg px-2 text-sm font-medium md:min-h-9', mode === id ? 'bg-background shadow-sm' : 'text-muted-foreground')}>{text}</button>
          ))}
        </div>

        {mode === 'one' ? (
          <section className="flex flex-col gap-3" aria-label="The issue">
            <Input aria-label="Title" value={one.title} maxLength={200} className="h-11 text-base md:h-9 md:text-sm" onChange={(e) => setOne({ ...one, title: e.target.value })} />
            <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
              {one.tags.map((t) => <span key={t} className="rounded-full border px-2 py-0.5">#{t}</span>)}
              <span>→ Triage, then the board you pick there</span>
            </p>
            <div role="tablist" aria-label="Issue text" className="flex gap-1 border-b">
              {(['write', 'preview'] as const).map((t) => (
                <button key={t} type="button" role="tab" aria-selected={tab === t} onClick={() => setTab(t)} className={cn('min-h-11 border-b-2 px-3 text-sm capitalize md:min-h-9', tab === t ? 'border-primary font-medium' : 'border-transparent text-muted-foreground')}>{t}</button>
              ))}
            </div>
            {tab === 'write' ? (
              <Textarea aria-label="Issue text" value={one.body} rows={10} className="text-base md:text-sm" onChange={(e) => setOne({ ...one, body: e.target.value })} />
            ) : (
              <pre data-testid="triage-preview-text" className="max-h-80 overflow-y-auto rounded-lg border bg-muted/40 p-3 text-xs break-words whitespace-pre-wrap">{previewBody(one, questions, preview.images.map((i) => i.name), ideaUrl ? `Idea #${idea.id} in mifal: ${ideaUrl}` : `Idea #${idea.id} in mifal (kept on the owner's machine)`)}</pre>
            )}
          </section>
        ) : split.isLoading ? (
          <div aria-busy="true" aria-label="Splitting the brief" className="space-y-3"><p className="text-sm text-muted-foreground">Splitting the brief into tickets…</p><Skeleton className="h-24 w-full" /><Skeleton className="h-24 w-full" /></div>
        ) : several.length === 0 ? (
          <p role="status" data-testid="triage-split-failed" className="rounded-xl border border-dashed p-3 text-sm">
            {split.error?.message ?? split.data?.split_error ?? 'The brief could not be split.'} One ticket is fine: pick One ticket.
          </p>
        ) : (
          <TicketCards tickets={several} onChange={setEdited} />
        )}

        {preview.images.length > 0 && (
          <section aria-label="Images" data-testid="triage-images" className="flex flex-col gap-2">
            <h3 className="text-sm font-semibold">Images attached ({preview.images.length})</h3>
            <ul className="flex flex-wrap gap-2">
              {preview.images.map((im) => (
                <li key={im.file_id}><img src={api.ideaFileUrl(repo, idea.id, im.file_id)} alt={im.name} className="size-16 rounded-lg border object-cover" /></li>
              ))}
            </ul>
          </section>
        )}

        {questions.length > 0 && (
          <section aria-label="Open questions" className="flex flex-col gap-2">
            <div className="flex items-center gap-2">
              <h3 className="flex-1 text-sm font-semibold">{kept(questions)} open question{kept(questions) === 1 ? '' : 's'} · {asking(questions)} ask me</h3>
              <Button type="button" variant="ghost" className="h-11 md:h-9" aria-expanded={qOpen} onClick={() => setQOpen(!qOpen)}>
                {qOpen ? 'Hide' : 'Review'}<ChevronDownIcon className={cn('transition-transform', qOpen && 'rotate-180')} aria-hidden />
              </Button>
            </div>
            {qOpen && (
              <>
                <p className="text-xs text-muted-foreground">The issue text never settles an open question. The run asks the ones you leave open, whatever the board’s autonomy.</p>
                <ul className="flex flex-col gap-2">{questions.map((q, i) => <QuestionCard key={i} q={q} index={i} onChange={(n) => setQuestion(i, n)} />)}</ul>
              </>
            )}
          </section>
        )}
      </div>
      <footer className="flex flex-wrap items-center gap-2 border-t p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
        <p data-testid="triage-status" className="min-w-0 flex-1 text-xs text-muted-foreground max-md:basis-full">
          {problem ?? `${kept(questions)} open · ${asking(questions)} ask me`}
        </p>
        <Button type="button" variant="outline" className="h-11 max-md:flex-1" disabled={create.isPending} onClick={onClose}>Cancel</Button>
        <Button type="button" data-testid="triage-create" className="h-11 max-md:flex-1" disabled={create.isPending || problem !== null} onClick={submit}>{label}</Button>
      </footer>
    </>
  )
}
