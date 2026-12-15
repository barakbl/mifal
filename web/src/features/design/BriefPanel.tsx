// The first stage of the design studio: the feature grill, then the Design brief (Markdown with fixed sections) to edit and approve.
import { useEffect, useRef, useState } from 'react'
import { CheckIcon, CircleAlertIcon, ExternalLinkIcon, FlameIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Skeleton } from '@/components/ui/skeleton'
import { GrillFlow } from '@/features/grill/GrillFlow'
import type { DesignBrief } from '@/lib/api/types'
import { useApproveBrief, useBrief, useSaveBrief } from './hooks'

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

const DESCRIPTION_MAX = 20000

export function BriefPanel({ number, title, body = '' }: { number: number; title: string; body?: string }) {
  const brief = useBrief(number)
  const save = useSaveBrief(number)
  const approve = useApproveBrief(number)
  const [markdown, setMarkdown] = useState('')
  const [hasUi, setHasUi] = useState(true)
  const [loaded, setLoaded] = useState(false)
  const [grilling, setGrilling] = useState(false)
  const [featureTitle, setFeatureTitle] = useState(title)
  const [description, setDescription] = useState('')
  const descriptionTouched = useRef(false)
  const [configuring, setConfiguring] = useState(false)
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
  const cut = description.trim().length > DESCRIPTION_MAX
  const regrill = () => {
    setFeatureTitle(titleOf(markdown) || title)
    edit(markdown)
    setConfiguring(true)
  }

  return (
    <section id="brief" aria-label="Design brief" data-testid="brief-panel" className="scroll-mt-20 space-y-3 rounded-xl border bg-card p-3.5 sm:p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold">Design brief</h2>
        {saved.approved && !dirty && <span className="rounded-full bg-status-ok/10 px-2 py-0.5 text-xs text-status-ok-text" data-testid="brief-approved">Approved</span>}
        {saved.approved && dirty && <span className="rounded-full bg-status-warn/10 px-2 py-0.5 text-xs text-status-warn-text" data-testid="brief-changed">Brief changed</span>}
        {saved.comment_url && (
          <a href={saved.comment_url} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1 text-xs underline" data-testid="brief-comment-link">
            Comment on the issue <ExternalLinkIcon className="size-3" aria-hidden />
          </a>
        )}
      </div>

      {grilling ? (
        <GrillFlow
          getContext={() => ({ kind: 'feature', feature: { title: featureTitle.trim(), description: description.trim().slice(0, DESCRIPTION_MAX), ticket: body } })}
          text={description}
          canApply={(r) => !!r.brief}
          preview={(r) => <pre className="max-h-64 overflow-auto text-xs break-words whitespace-pre-wrap">{r.brief ? briefMarkdown(r.brief) : ''}</pre>}
          applyLabel="Use this brief"
          onApply={(r) => {
            if (!r.brief) return
            if (hasBrief && dirty && !window.confirm('Replace your edits to the brief with this one?')) return
            setMarkdown(briefMarkdown(r.brief))
            setHasUi(r.brief.has_ui)
          }}
          onClose={() => setGrilling(false)}
        />
      ) : (
        <>
          {(!hasBrief || configuring) && (
            <div className="space-y-2" data-testid="brief-start">
              <p className="text-sm text-muted-foreground">Start with a short interview about the feature. It ends in a brief you can edit.</p>
              <label htmlFor="brief-title" className="text-sm font-medium">Feature</label>
              <Input id="brief-title" data-testid="brief-title" value={featureTitle} maxLength={300} onChange={(e) => setFeatureTitle(e.target.value)} className="max-md:h-11" />
              <label htmlFor="brief-description" className="text-sm font-medium">What should it do?</label>
              {prefilled && <p id="brief-prefilled" data-testid="brief-prefilled" className="text-xs text-muted-foreground">Filled in from the issue text. Edit it or replace it.</p>}
              <Textarea
                id="brief-description" data-testid="brief-description" rows={prefilled ? 12 : 3} value={description} onChange={(e) => edit(e.target.value)}
                aria-describedby={[prefilled ? 'brief-prefilled' : '', cut ? 'brief-cut' : ''].filter(Boolean).join(' ') || undefined}
              />
              {cut && (
                <p id="brief-cut" role="status" className="text-xs text-status-warn-text" data-testid="brief-cut">
                  Cut to the first {DESCRIPTION_MAX.toLocaleString('en-US')} characters of {description.trim().length.toLocaleString('en-US')} for the description.
                  The full ticket is still sent to the grill as "The ticket as written".
                </p>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <Button type="button" disabled={!featureTitle.trim()} onClick={() => { setConfiguring(false); setGrilling(true) }} data-testid="brief-grill" className="max-md:min-h-11">
                  <FlameIcon /> Grill me
                </Button>
                {hasBrief && <Button type="button" variant="ghost" onClick={() => setConfiguring(false)} className="max-md:min-h-11">Cancel</Button>}
                {!featureTitle.trim() && <span className="text-xs text-muted-foreground" data-testid="brief-grill-hint">Name the feature to start.</span>}
              </div>
            </div>
          )}
          {hasBrief && !configuring && (
            <div className="space-y-2">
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
                <Button type="button" disabled={approve.isPending || !dirty && saved.approved} onClick={() => approve.mutate({ markdown, has_ui: hasUi })} data-testid="brief-approve" className="max-md:min-h-11">
                  <CheckIcon /> {approve.isPending ? 'Approving…' : 'Approve brief'}
                </Button>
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
            </div>
          )}
        </>
      )}
    </section>
  )
}
