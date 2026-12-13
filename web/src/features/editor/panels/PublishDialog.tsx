import { useEffect, useMemo, useState } from 'react'
import { useAutoFocus } from '@/hooks/use-mobile'
import { Loader2, TriangleAlert } from 'lucide-react'
import type { ValidationIssue } from '@/lib/api/types'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { useEditorActions } from '../actions'
import { useEditor } from '../lib/context'
import { diffGraphs } from '../lib/diff'
import { useIssues } from '../lib/queries'
import { usePersistence } from '../persistence'
import { countIssues } from '../model/validation'
import { IssuesList } from './IssuesList'

const NOTE_MAX = 500

function changeSummary(d: ReturnType<typeof diffGraphs>): string {
  const parts: string[] = []
  const n = d.nodes
  if (n.added.length) parts.push(`${n.added.length} node${n.added.length === 1 ? '' : 's'} added`)
  if (n.removed.length) parts.push(`${n.removed.length} removed`)
  if (n.changed.length) parts.push(`${n.changed.length} changed`)
  if (n.moved.length) parts.push(`${n.moved.length} moved`)
  const e = d.edges
  const ec = e.added.length + e.removed.length + e.changed.length
  if (ec) parts.push(`${ec} connection${ec === 1 ? '' : 's'} changed`)
  return parts.join(', ')
}

/** Save = publish a new immutable version. Optional note, optional "Activate now"; 422s show up inline. */
export function PublishDialog() {
  const autoFocusOk = useAutoFocus()
  const p = usePersistence()
  const actions = useEditorActions()
  const graph = useEditor((s) => s.graph)
  const { issues: localIssues } = useIssues()
  const problems = countIssues(localIssues)
  const [note, setNote] = useState('')
  const [activate, setActivate] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<{ detail: string; issues: ValidationIssue[] } | null>(null)
  const open = p.publishOpen
  const activeNow = p.activeVersion != null
  // Whether the workflow was active when the dialog opened. The default of "Activate now" and its hint both come from
  // this one snapshot: the workflow detail can be refetched while the dialog is open (an SSE `workflows` event, a
  // failed activation), and the hint must not flip to "This workflow is inactive" under a ticked box.
  const [wasActive, setWasActive] = useState(activeNow)

  // fresh form every time the dialog opens
  useEffect(() => {
    if (open) {
      setNote('')
      setWasActive(activeNow)
      setActivate(activeNow)
      setFailure(null)
      setBusy(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const summary = useMemo(
    () => (open && p.detail.latest ? changeSummary(diffGraphs(p.detail.latest, graph)) : ''),
    [open, p.detail.latest, graph],
  )

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (busy) return
    setBusy(true)
    setFailure(null)
    const r = await p.publish({ note, activate })
    setBusy(false)
    if (!r.ok) setFailure({ detail: r.detail, issues: r.issues })
  }

  return (
    <ResponsiveModal
      open={open}
      onOpenChange={(o) => !busy && p.setPublishOpen(o)}
      title={`Publish v${p.nextVersion}`}
      description="Publishing saves what is on the canvas as a new, immutable version. You can restore any version to the draft later."
    >
      <form onSubmit={submit} data-testid="publish-dialog" className="grid gap-4">
        {summary && (
          <p data-testid="publish-summary" className="text-xs text-muted-foreground">
            Since v{p.latestVersion}: {summary}.
          </p>
        )}
        <div className="grid gap-1.5">
          <label htmlFor="publish-note" className="text-xs font-medium text-muted-foreground">
            Note <span className="font-normal">(optional)</span>
          </label>
          <Textarea
            id="publish-note"
            data-testid="publish-note"
            value={note}
            maxLength={NOTE_MAX}
            rows={3}
            placeholder="What changed in this version?"
            autoFocus={autoFocusOk}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>

        <label className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg border p-3 has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/50 md:min-h-0">
          <input
            type="checkbox"
            data-testid="publish-activate"
            checked={activate}
            onChange={(e) => { setActivate(e.target.checked); setFailure(null) }}
            className="mt-0.5 size-5 shrink-0 accent-[var(--primary)] md:size-4"
          />
          <span className="min-w-0 text-sm leading-snug">
            <span className="font-medium">Activate now</span>
            <span className="block text-xs text-muted-foreground">
              {wasActive
                ? `New issues run on v${p.nextVersion}. Runs already started keep their version.`
                : 'This workflow is inactive. Activating starts it taking issues.'}
            </span>
          </span>
        </label>

        {problems.errors > 0 && !failure && (
          <p className="flex items-start gap-2 rounded-lg bg-status-warn/12 px-3 py-2 text-xs" data-testid="publish-problems">
            <TriangleAlert className="mt-px size-3.5 shrink-0 text-status-warn-text" aria-hidden />
            <span>
              This workflow has {problems.errors} error{problems.errors === 1 ? '' : 's'}. It can be published, but it cannot be activated until they are fixed.
            </span>
          </p>
        )}

        {failure && (
          <div role="alert" data-testid="publish-error" className="grid gap-2">
            <p className="text-sm font-medium text-destructive">
              {activate && failure.issues.length ? `Can’t activate v${p.nextVersion}, so nothing was published.` : failure.detail}
            </p>
            {failure.issues.length > 0 && (
              <IssuesList
                issues={failure.issues}
                onPick={(i) => {
                  p.setPublishOpen(false)
                  actions.focusIssue({ nodeId: i.node_id ?? undefined, edgeId: i.edge_id ?? undefined })
                }}
              />
            )}
            {failure.issues.length > 0 && (
              <p className="text-xs text-muted-foreground">Fix these, or untick “Activate now” to publish without activating.</p>
            )}
          </div>
        )}

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button type="button" variant="ghost" className="max-md:h-11" disabled={busy} onClick={() => p.setPublishOpen(false)}>Cancel</Button>
          <Button type="submit" data-testid="publish-submit" className="max-md:h-11" disabled={busy}>
            {busy && <Loader2 className="animate-spin" />}
            Publish v{p.nextVersion}
          </Button>
        </div>
      </form>
    </ResponsiveModal>
  )
}
