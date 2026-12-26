// The first stage of the design studio: the feature grill, then the Design brief (Markdown with fixed sections) to edit and approve.
import { useEffect, useRef, useState } from 'react'
import { CheckIcon, CircleAlertIcon, ExternalLinkIcon, FileTextIcon, FlameIcon, TriangleAlertIcon, Undo2Icon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { Skeleton } from '@/components/ui/skeleton'
import { GrillFlow } from '@/features/grill/GrillFlow'
import { useGrillFinish } from '@/hooks/use-runtime'
import type { DesignBrief, GrillContext } from '@/lib/api/types'
import { useApproveBrief, useBrief, useSaveBrief } from './hooks'
import { StartForm, DESCRIPTION_MAX, type GrillChoice } from './StartForm'
import { unansweredCount, withDesignerDecides } from './questions'

const orNone = (items: string[]) => items.filter((i) => i.trim()).map((i) => `- ${i}`).join('\n') || '- (none)'

/** Mirrors server design_brief.brief_markdown: the fixed sections, with the has-UI flag in a marker line. */
export function briefMarkdown(b: DesignBrief): string {
  const screens = b.screens
    .map((s) => [`- **${s.name}**${s.purpose.trim() ? `: ${s.purpose}` : ''}`, ...s.states.filter((x) => x.trim()).map((x) => `  - ${x}`)].join('\n'))
    .join('\n')
  return [
    `# ${b.title.trim() || 'Design brief'}`,
    `<!-- has-ui: ${b.has_ui} -->`,
    `## Goals\n${orNone(b.goals)}`, `## Users\n${orNone(b.users)}`, `## Screens\n${screens || '- (none)'}`,
    `## Data shown\n${orNone(b.data_shown)}`, `## Constraints\n${orNone(b.constraints)}`,
    `## Out of scope\n${orNone(b.out_of_scope)}`, `## Open questions\n${orNone(b.open_questions)}`,
  ].join('\n\n') + '\n'
}

const HAS_UI_LINE = /^<!--\s*has-ui:\s*(?:true|false)\s*-->$/m

/** The Markdown with its has-UI marker line set to `hasUi` (added under the title when missing). */
function withHasUi(md: string, hasUi: boolean): string {
  const line = `<!-- has-ui: ${hasUi} -->`
  if (HAS_UI_LINE.test(md)) return md.replace(HAS_UI_LINE, line)
  const nl = md.indexOf('\n')
  return nl < 0 ? `${md}\n${line}\n` : `${md.slice(0, nl + 1)}${line}\n${md.slice(nl + 1)}`
}

const titleOf = (md: string) => /^#\s+(.+)$/m.exec(md)?.[1].trim() ?? ''

/** What the next action of the brief step says: approve it, approve the edit, or go on to the options. */
function NextCard({ tone, title, text, children }: { tone?: 'warn'; title: string; text: string; children?: React.ReactNode }) {
  return (
    <div data-testid="brief-next" className={`flex flex-wrap items-center gap-3 rounded-xl border p-3.5 lg:col-span-2 ${tone === 'warn' ? 'border-status-warn-text/40 bg-status-warn/10' : 'bg-card'}`}>
      <div className="min-w-0 flex-1 basis-56">
        <p className="text-sm font-semibold">{title}</p>
        <p className="text-sm text-muted-foreground">{text}</p>
      </div>
      {children && <div className="flex flex-wrap gap-2 max-md:w-full">{children}</div>}
    </div>
  )
}

export function BriefPanel({ number, title, body = '' }: { number: number; title: string; body?: string }) {
  const brief = useBrief(number)
  const save = useSaveBrief(number)
  const approve = useApproveBrief(number)
  const finish = useGrillFinish()
  const [markdown, setMarkdown] = useState('')
  const [hasUi, setHasUi] = useState(true)
  const [loaded, setLoaded] = useState(false)
  const [grilling, setGrilling] = useState(false)
  const [featureTitle, setFeatureTitle] = useState(title)
  const [description, setDescription] = useState('')
  const descriptionTouched = useRef(false)
  const [configuring, setConfiguring] = useState(false)
  const [skipError, setSkipError] = useState<string | null>(null)
  useEffect(() => {
    if (brief.data && !loaded) {
      setMarkdown(brief.data.markdown)
      savedMd.current = brief.data.markdown
      setHasUi(brief.data.has_ui)
      setLoaded(true)
    }
  }, [brief.data, loaded])
  // the answers to the open questions change the saved brief from outside the editor: follow it unless the person is editing
  const savedMd = useRef('')
  useEffect(() => {
    if (!brief.data || !loaded) return
    const next = brief.data.markdown
    if (next !== savedMd.current) {
      setMarkdown((cur) => (cur === savedMd.current ? next : cur))
      savedMd.current = next
    }
  }, [brief.data, loaded])
  useEffect(() => {
    if (title && !featureTitle) setFeatureTitle(title)
  }, [title, featureTitle])
  // the box starts from the issue's body, once, and only while nobody has typed in it
  useEffect(() => {
    if (body && !descriptionTouched.current && !description) setDescription(body)
  }, [body, description])
  const edit = (text: string) => {
    descriptionTouched.current = true
    setDescription(text)
  }
  if (brief.isPending) return <Skeleton className="h-40 rounded-xl" aria-busy="true" data-testid="brief-loading" />
  if (!brief.data) {
    return (
      <div role="alert" data-testid="brief-error" className="flex flex-wrap items-center gap-3 rounded-xl border border-status-fail-text/30 p-4 text-sm text-status-fail-text">
        <CircleAlertIcon className="size-4 shrink-0" aria-hidden />
        <span className="min-w-0 flex-1">{brief.error instanceof Error ? brief.error.message : 'Could not load the design brief.'}</span>
        <Button variant="outline" size="sm" className="max-md:h-11" onClick={() => void brief.refetch()}>Retry</Button>
      </div>
    )
  }
  const saved = brief.data
  const dirty = markdown !== saved.markdown || hasUi !== saved.has_ui
  const hasBrief = markdown.trim().length > 0
  const mutationError = approve.error ?? save.error
  const prefilled = !!body && !descriptionTouched.current && description === body
  const open = unansweredCount(markdown)
  const context = (): GrillContext => ({ kind: 'feature', feature: { title: featureTitle.trim(), description: description.trim().slice(0, DESCRIPTION_MAX), ticket: body } })
  const regrill = () => {
    setFeatureTitle(titleOf(markdown) || title)
    edit(markdown)
    setConfiguring(true)
  }
  const replaceOk = () => !(hasBrief && dirty) || window.confirm('Replace your edits to the brief with this one?')
  // "Skip questions": the brief is written without the interview and every open question is left to the designer
  const startSkipping = () => {
    setSkipError(null)
    finish.mutate({ context: context(), level: 'shallow', text: description.trim(), answers: [] }, {
      onSuccess: (r) => {
        if (!r.brief) { setSkipError('The designer did not return a brief. Try again, or use the full grill.'); return }
        if (!replaceOk()) return
        const ui = r.brief.has_ui
        const written = briefMarkdown(r.brief)
        // with screens the designer answers each question in the build; with none there is no designer, so the coder decides,
        // except the questions about a dialog or a window: the server knows them, so the brief is saved first
        const md = ui ? withDesignerDecides(written, true) : written
        setConfiguring(false)
        setMarkdown(md)
        setHasUi(ui)
        save.mutate({ markdown: md, has_ui: ui }, {
          onSuccess: (state) => {
            if (ui) return
            const noScreens = withDesignerDecides(written, false, state.surface_questions ?? [])
            setMarkdown(noScreens)
            save.mutate({ markdown: noScreens, has_ui: false })
          },
        })
      },
      onError: (e) => setSkipError(e instanceof Error ? e.message : 'The brief could not be written.'),
    })
  }
  const onStart = (grill: GrillChoice) => {
    if (grill === 'skip') startSkipping()
    else { setConfiguring(false); setGrilling(true) }
  }
  const edited = saved.approved && dirty
  const status = edited
    ? <span className="inline-flex items-center gap-1 rounded-full bg-status-warn/10 px-2 py-0.5 text-xs text-status-warn-text" data-testid="brief-changed"><TriangleAlertIcon className="size-3" aria-hidden />Edited after approval</span>
    : saved.approved
      ? <span className="inline-flex items-center gap-1 rounded-full bg-status-ok/10 px-2 py-0.5 text-xs text-status-ok-text" data-testid="brief-approved"><CheckIcon className="size-3" aria-hidden />Approved</span>
      : hasBrief ? <span className="rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground" data-testid="brief-draft">Draft</span> : null
  const approveBtn = (label: string) => (
    <Button type="button" disabled={approve.isPending} onClick={() => approve.mutate({ markdown, has_ui: hasUi })} data-testid="brief-approve" className="max-md:min-h-11 max-md:flex-1">
      <CheckIcon /> {approve.isPending ? 'Approving…' : label}
    </Button>
  )

  if (grilling) {
    return (
      <section id="brief" aria-label="Design brief" data-testid="brief-panel" className="scroll-mt-20 space-y-3 rounded-xl border bg-card p-3.5 sm:p-4 lg:col-span-2">
        <h2 className="text-sm font-semibold">Design brief</h2>
        <GrillFlow
          getContext={context}
          text={description}
          canApply={(r) => !!r.brief}
          preview={(r) => <pre className="max-h-64 overflow-auto text-xs break-words whitespace-pre-wrap">{r.brief ? briefMarkdown(r.brief) : ''}</pre>}
          applyLabel="Use this brief"
          onApply={(r) => {
            if (!r.brief) return
            if (!replaceOk()) return
            setMarkdown(briefMarkdown(r.brief))
            setHasUi(r.brief.has_ui)
          }}
          onClose={() => setGrilling(false)}
        />
      </section>
    )
  }
  if (!hasBrief || configuring) {
    return (
      <StartForm
        number={number} title={featureTitle} onTitle={setFeatureTitle} description={description} onDescription={edit} prefilled={prefilled}
        onStart={onStart} starting={finish.isPending || save.isPending} onCancel={hasBrief ? () => setConfiguring(false) : undefined} error={skipError}
      />
    )
  }
  return (
    <>
      {saved.approved && !edited ? (
        <NextCard title="Brief approved" text="Next: set up the design options.">
          <Link to="?step=options" data-action="nav" className="inline-flex min-h-11 items-center rounded-lg border px-3 text-sm font-medium hover:bg-muted/50 md:min-h-9">Go to Options</Link>
        </NextCard>
      ) : edited ? (
        <NextCard tone="warn" title="Approve the edit" text="You changed the brief after approving it. Approve again so the next build uses it.">
          <Button type="button" variant="outline" onClick={() => { setMarkdown(saved.markdown); setHasUi(saved.has_ui) }} data-testid="brief-undo" className="max-md:min-h-11 max-md:flex-1"><Undo2Icon /> Undo edit</Button>
          {approveBtn('Approve again')}
        </NextCard>
      ) : (
        <NextCard
          title="Approve the brief"
          text={open > 0 ? `${open} question${open === 1 ? ' is' : 's are'} open: answer ${open === 1 ? 'it' : 'them'}, let the designer decide, or skip for now.` : 'Read it, edit it if needed, then approve it.'}
        >
          {approveBtn('Approve brief')}
        </NextCard>
      )}
      <section id="brief" aria-label="Design brief" data-testid="brief-panel" className="scroll-mt-20 space-y-3 rounded-xl border bg-card p-3.5 sm:p-4">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="flex items-center gap-1.5 text-sm font-semibold"><FileTextIcon className="size-4" aria-hidden />Design brief</h2>
          {status}
          {saved.comment_url && (
            <a href={saved.comment_url} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1 text-xs underline" data-testid="brief-comment-link">
              Comment on the issue <ExternalLinkIcon className="size-3" aria-hidden />
            </a>
          )}
        </div>
        <label htmlFor="brief-text" className="sr-only">Brief (Markdown)</label>
        <Textarea id="brief-text" data-testid="brief-text" rows={16} value={markdown} maxLength={40000} onChange={(e) => setMarkdown(e.target.value)} className="font-mono text-xs" />
        <label className="flex min-h-11 items-center gap-2 text-sm md:min-h-9">
          <input type="checkbox" checked={hasUi} onChange={(e) => { setHasUi(e.target.checked); setMarkdown((m) => withHasUi(m, e.target.checked)) }} data-testid="brief-has-ui" className="size-4 accent-primary" />
          The feature has a UI
        </label>
        {saved.demos_exist && dirty && (
          <p className="text-xs text-muted-foreground" data-testid="brief-demos-note">Demos exist: an edit goes to the editing stage as a change request.</p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" disabled={!dirty || save.isPending} onClick={() => save.mutate({ markdown, has_ui: hasUi })} data-testid="brief-save" className="max-md:min-h-11">
            {save.isPending ? 'Saving…' : 'Save draft'}
          </Button>
          <Button type="button" variant="ghost" onClick={regrill} data-testid="brief-regrill" className="max-md:min-h-11">
            <FlameIcon /> Grill again
          </Button>
        </div>
        {mutationError && (
          <p role="alert" data-testid="brief-error-line" className="text-sm text-status-fail-text">
            {mutationError instanceof Error ? mutationError.message : 'The brief could not be saved.'}
          </p>
        )}
      </section>
    </>
  )
}
