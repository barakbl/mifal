// The first stage of the design studio: the feature grill, then the Design brief (Markdown with fixed sections) to edit and approve.
import { useEffect, useState } from 'react'
import { CheckIcon, ExternalLinkIcon, FlameIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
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

export function BriefPanel({ number, title }: { number: number; title: string }) {
  const brief = useBrief(number)
  const save = useSaveBrief(number)
  const approve = useApproveBrief(number)
  const [markdown, setMarkdown] = useState('')
  const [hasUi, setHasUi] = useState(true)
  const [loaded, setLoaded] = useState(false)
  const [grilling, setGrilling] = useState(false)
  const [featureTitle, setFeatureTitle] = useState(title)
  const [description, setDescription] = useState('')
  useEffect(() => {
    if (brief.data && !loaded) {
      setMarkdown(brief.data.markdown)
      setHasUi(brief.data.has_ui)
      setLoaded(true)
    }
  }, [brief.data, loaded])
  if (!brief.data) return null
  const saved = brief.data
  const dirty = markdown !== saved.markdown || hasUi !== saved.has_ui
  const hasBrief = markdown.trim().length > 0

  return (
    <section aria-label="Design brief" data-testid="brief-panel" className="space-y-3 rounded-xl border bg-card p-3.5 sm:p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold">Design brief</h2>
        {saved.approved && !dirty && <span className="rounded-full bg-status-ok/10 px-2 text-xs text-status-ok-text" data-testid="brief-approved">Approved</span>}
        {saved.approved && dirty && <span className="rounded-full bg-status-warn/10 px-2 text-xs text-status-warn-text" data-testid="brief-changed">Brief changed</span>}
        {saved.comment_url && (
          <a href={saved.comment_url} target="_blank" rel="noreferrer" className="ml-auto inline-flex items-center gap-1 text-xs underline" data-testid="brief-comment-link">
            Comment on the issue <ExternalLinkIcon className="size-3" aria-hidden />
          </a>
        )}
      </div>

      {grilling ? (
        <GrillFlow
          getContext={() => ({ kind: 'feature', feature: { title: featureTitle.trim(), description: description.trim() } })}
          text={description}
          canApply={(r) => !!r.brief}
          preview={(r) => <pre className="max-h-64 overflow-auto text-xs break-words whitespace-pre-wrap">{r.brief ? briefMarkdown(r.brief) : ''}</pre>}
          applyLabel="Use this brief"
          onApply={(r) => {
            if (!r.brief) return
            setMarkdown(briefMarkdown(r.brief))
            setHasUi(r.brief.has_ui)
          }}
          onClose={() => setGrilling(false)}
        />
      ) : (
        <>
          {!hasBrief && (
            <div className="space-y-2" data-testid="brief-start">
              <p className="text-sm text-muted-foreground">Start with a short interview about the feature. It ends in a brief you can edit.</p>
              <label htmlFor="brief-title" className="text-sm font-medium">Feature</label>
              <Input id="brief-title" data-testid="brief-title" value={featureTitle} maxLength={300} onChange={(e) => setFeatureTitle(e.target.value)} className="max-md:h-11" />
              <label htmlFor="brief-description" className="text-sm font-medium">What should it do?</label>
              <Textarea id="brief-description" data-testid="brief-description" rows={3} value={description} maxLength={20000} onChange={(e) => setDescription(e.target.value)} />
              <Button type="button" disabled={!featureTitle.trim()} onClick={() => setGrilling(true)} data-testid="brief-grill" className="max-md:min-h-11">
                <FlameIcon /> Grill me
              </Button>
            </div>
          )}
          {hasBrief && (
            <div className="space-y-2">
              <label htmlFor="brief-text" className="sr-only">Brief (Markdown)</label>
              <Textarea id="brief-text" data-testid="brief-text" rows={16} value={markdown} maxLength={40000} onChange={(e) => setMarkdown(e.target.value)} className="font-mono text-xs" />
              <label className="flex min-h-11 items-center gap-2 text-sm md:min-h-9">
                <input type="checkbox" checked={hasUi} onChange={(e) => setHasUi(e.target.checked)} data-testid="brief-has-ui" className="size-4 accent-primary" />
                The feature has a UI
              </label>
              {saved.demos_exist && dirty && (
                <p className="text-xs text-muted-foreground" data-testid="brief-demos-note">Demos exist: an edit goes to the editing stage as a change request.</p>
              )}
              <div className="flex flex-wrap gap-2">
                <Button type="button" disabled={approve.isPending || !dirty && saved.approved} onClick={() => approve.mutate({ markdown, has_ui: hasUi })} data-testid="brief-approve" className="max-md:min-h-11">
                  <CheckIcon /> Approve brief
                </Button>
                <Button type="button" variant="outline" disabled={!dirty || save.isPending} onClick={() => save.mutate({ markdown, has_ui: hasUi })} data-testid="brief-save" className="max-md:min-h-11">
                  Save draft
                </Button>
                <Button type="button" variant="ghost" onClick={() => setGrilling(true)} data-testid="brief-regrill" className="max-md:min-h-11">
                  <FlameIcon /> Grill again
                </Button>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  )
}
