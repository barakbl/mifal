// The Design brief of the studio: first the feature grill, then the brief as editable Markdown with fixed sections.
import { useState } from 'react'
import { CheckIcon, CircleAlertIcon, ExternalLinkIcon, FlameIcon, LoaderCircleIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { GrillFlow } from '@/features/grill/GrillFlow'
import type { GrillFinishResponse } from '@/lib/api/types'
import { useBrief, useDesignIssue, useSaveBrief } from './hooks'

function BriefPreview({ res }: { res: GrillFinishResponse }) {
  const b = res.brief
  if (!b) return null
  return (
    <div className="space-y-1.5 text-sm" data-testid="brief-preview">
      <p className="font-medium break-words">{b.summary}</p>
      <p className="text-xs text-muted-foreground">
        {b.screens.length} {b.screens.length === 1 ? 'screen' : 'screens'} · {b.has_ui ? 'Has a UI' : 'No UI'}
        {b.has_ui_reason ? ` (${b.has_ui_reason})` : ''}
      </p>
    </div>
  )
}

/** Shown above the canvas. `parked`: the run still waits, so the brief can be approved. */
export function BriefPanel({ number, parked, hasDemos }: { number: number; parked: boolean; hasDemos: boolean }) {
  const brief = useBrief(number)
  const issue = useDesignIssue(number, !brief.data?.markdown)
  const save = useSaveBrief(number)
  const [grilling, setGrilling] = useState(false)
  const [draft, setDraft] = useState<{ markdown: string; hasUi: boolean } | null>(null) // unsaved edits or a fresh grill result
  const [text, setText] = useState('')

  if (brief.isPending) return <div className="h-24 animate-pulse rounded-xl bg-muted/40" aria-busy="true" data-testid="brief-loading" />
  if (brief.isError) {
    return (
      <div role="alert" data-testid="brief-error" className="flex flex-wrap items-center gap-3 rounded-xl border border-status-fail-text/30 p-4 text-sm text-status-fail-text">
        <CircleAlertIcon className="size-4 shrink-0" aria-hidden />
        <span className="min-w-0 flex-1">{brief.error instanceof Error ? brief.error.message : 'Could not load the brief.'}</span>
        <Button variant="outline" size="sm" className="max-md:h-11" onClick={() => void brief.refetch()}>Retry</Button>
      </div>
    )
  }

  const saved = brief.data
  const hasSaved = saved.markdown.trim().length > 0
  const markdown = draft?.markdown ?? saved.markdown
  const hasUi = draft?.hasUi ?? saved.has_ui
  const dirty = draft !== null && (draft.markdown !== saved.markdown || draft.hasUi !== saved.has_ui)

  // no brief yet and none being edited: the grill is the first stage
  if (!hasSaved && draft === null) {
    return (
      <section aria-label="Design brief" data-testid="brief-start" className="space-y-3 rounded-xl border bg-card p-3.5 sm:p-4">
        <div>
          <h2 className="text-sm font-semibold">Design brief</h2>
          <p className="text-sm text-muted-foreground">Answer a few questions about the feature first. The planner turns them into a brief you can edit.</p>
        </div>
        {grilling ? (
          <GrillFlow
            text={text}
            applyLabel="Use this brief"
            getContext={() => ({ kind: 'feature', feature: { title: issue.data?.title ?? `#${number}`, body: issue.data?.body ?? '', number } })}
            preview={(res) => <BriefPreview res={res} />}
            canApply={(res) => !!res.brief && !!res.brief_markdown}
            onApply={(res) => setDraft({ markdown: res.brief_markdown ?? '', hasUi: res.brief?.has_ui ?? true })}
            onClose={() => setGrilling(false)}
          />
        ) : (
          <div className="space-y-2">
            <label htmlFor="brief-idea" className="text-sm font-medium">What do you want to design? <span className="font-normal text-muted-foreground">(optional)</span></label>
            <Textarea id="brief-idea" data-testid="brief-idea" rows={3} maxLength={5000} value={text} onChange={(e) => setText(e.target.value)} placeholder="Anything the issue does not say yet" />
            <Button disabled={!parked || issue.isPending} onClick={() => setGrilling(true)} data-testid="brief-grill-start" className="max-md:min-h-11 max-md:w-full">
              <FlameIcon /> Start the grill
            </Button>
          </div>
        )}
      </section>
    )
  }

  const approve = () => save.mutate({ markdown, has_ui: hasUi }, { onSuccess: () => setDraft(null) })
  return (
    <section aria-label="Design brief" data-testid="brief-editor" className="space-y-3 rounded-xl border bg-card p-3.5 sm:p-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-sm font-semibold">Design brief</h2>
        {hasSaved && !dirty && <span className="inline-flex items-center gap-1 text-xs text-muted-foreground" data-testid="brief-saved"><CheckIcon className="size-3.5" aria-hidden /> Approved</span>}
        {dirty && <span className="text-xs text-muted-foreground" data-testid="brief-dirty">Not approved yet</span>}
        {saved.comment_url && (
          <a href={saved.comment_url} target="_blank" rel="noreferrer" data-testid="brief-comment" className="ml-auto inline-flex min-h-11 items-center gap-1 text-xs underline underline-offset-2 md:min-h-0">
            Comment on the issue <ExternalLinkIcon className="size-3.5" aria-hidden />
          </a>
        )}
      </div>
      <Textarea
        aria-label="Design brief (Markdown)" data-testid="brief-text" value={markdown} readOnly={!parked}
        onChange={(e) => { setDraft({ markdown: e.target.value, hasUi }); save.reset() }}
        className="min-h-80 w-full font-mono text-xs"
      />
      <label className="flex min-h-11 items-center gap-2 text-sm md:min-h-0">
        <input
          type="checkbox" data-testid="brief-has-ui" className="size-4 accent-primary" checked={hasUi} disabled={!parked}
          onChange={(e) => { setDraft({ markdown, hasUi: e.target.checked }); save.reset() }}
        />
        This feature has a UI <span className="text-xs text-muted-foreground">(the planner's call; change it if it is wrong)</span>
      </label>
      {hasDemos && dirty && (
        <p className="text-xs text-muted-foreground" data-testid="brief-change-note">
          Demos exist: this change is sent to the editing stage as a change request.
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2" aria-live="polite">
        <Button onClick={approve} disabled={!parked || save.isPending || (hasSaved && !dirty)} data-testid="brief-approve" className="max-md:min-h-11 max-md:w-full">
          {save.isPending ? <LoaderCircleIcon className="animate-spin motion-reduce:animate-none" /> : <CheckIcon />}
          Approve brief
        </Button>
        {!hasSaved && (
          <Button variant="ghost" onClick={() => setDraft(null)} disabled={save.isPending} data-testid="brief-redo" className="max-md:min-h-11">
            Start over
          </Button>
        )}
        {save.isError && (
          <p role="alert" data-testid="brief-save-error" className="min-w-0 flex-1 text-sm break-words text-status-fail-text">
            {save.error instanceof Error ? save.error.message : 'Could not save the brief'}
          </p>
        )}
      </div>
    </section>
  )
}
