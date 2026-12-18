import { type Ref, useState } from 'react'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { SKILL_EXTRA_TOOLS, type Skill, type SkillExtraTool } from '@/lib/api/types'
import { useSkill } from './hooks'
import { RiskBadges } from './SkillList'

const TOOL_TEXT: Record<SkillExtraTool, { name: string; help: string }> = {
  WebSearch: { name: 'Web search', help: 'Search the web.' },
  WebFetch: { name: 'Fetch web pages', help: 'Download the content of a URL.' },
  ReadRepo: { name: 'Read the repo', help: 'Read files in the repo, read-only.' },
  ReadBrain: { name: 'Read the brain', help: 'Read this repo\'s brain notes and search them.' },
}

/** The first time a skill is turned on (and after a new version): what it is, what it can do, which extra tools to allow. */
export function EnableReviewDialog({ skill, busy, onCancel, onApprove }: {
  skill: Skill | null
  busy: boolean
  onCancel: () => void
  onApprove: (tools: SkillExtraTool[]) => void
}) {
  return (
    <ResponsiveModal open={skill != null} onOpenChange={(o) => { if (!o) onCancel() }} title={skill ? `Turn on ${skill.label}?` : 'Turn on skill'} description="Review the skill and choose which extra tools it may use." wide>
      {skill && <EnableReviewDialogBody key={`${skill.id}-${skill.current_version}`} skill={skill} busy={busy} onCancel={onCancel} onApprove={onApprove} />}
    </ResponsiveModal>
  )
}

/** The review itself, also shown inline in the skill detail to approve an update (no second modal on a phone). */
export function EnableReviewDialogBody({ skill, busy, onCancel, onApprove, initialTools = [], approveLabel = 'Approve and turn on', headingRef, heading }: { headingRef?: Ref<HTMLHeadingElement>; heading?: string; skill: Skill; busy: boolean; onCancel: () => void; onApprove: (tools: SkillExtraTool[]) => void; initialTools?: SkillExtraTool[]; approveLabel?: string }) {
  const detail = useSkill(skill.id)
  const [tools, setTools] = useState<SkillExtraTool[]>(initialTools)
  const files = detail.data?.files ?? []
  return (
    <div className="space-y-4" data-testid="enable-review">
      {heading && <h3 ref={headingRef} tabIndex={-1} className="text-base font-semibold outline-none">{heading}</h3>}
      <section>
        <h3 className="text-sm font-medium">Summary</h3>
        <p className="mt-1 text-sm text-muted-foreground">{skill.purpose || 'No summary.'}</p>
      </section>
      <section>
        <h3 className="text-sm font-medium">Risk flags</h3>
        <div className="mt-1 flex flex-wrap gap-1.5">
          {skill.risks.length === 0 ? <span className="text-sm text-muted-foreground">None found.</span> : <RiskBadges risks={skill.risks} max={20} />}
        </div>
      </section>
      <section>
        <h3 className="text-sm font-medium">Files</h3>
        {detail.isPending ? <Skeleton className="mt-1 h-10 w-full" /> : files.length === 0 ? (
          <p className="mt-1 text-sm text-muted-foreground">No files.</p>
        ) : (
          <ul data-testid="review-files" className="mt-1 max-h-32 space-y-0.5 overflow-auto font-mono text-xs">
            {files.map((f) => <li key={f.path} className="truncate">{f.path}</li>)}
          </ul>
        )}
      </section>
      <fieldset>
        <legend className="text-sm font-medium">Extra tools it asks for</legend>
        <p className="text-xs text-muted-foreground">Tick the ones you allow. Anything unticked stays off.</p>
        <div className="mt-2 space-y-1">
          {SKILL_EXTRA_TOOLS.map((t) => (
            <label key={t} className="flex min-h-11 cursor-pointer items-start gap-3 rounded-lg px-1 py-1.5 md:min-h-0">
              <input
                type="checkbox"
                className="mt-0.5 size-4 accent-primary"
                data-testid={`tool-${t}`}
                checked={tools.includes(t)}
                onChange={(e) => setTools((cur) => (e.target.checked ? [...cur, t] : cur.filter((x) => x !== t)))}
              />
              <span className="text-sm"><span className="font-medium">{TOOL_TEXT[t].name}</span><span className="block text-xs text-muted-foreground">{TOOL_TEXT[t].help}</span></span>
            </label>
          ))}
        </div>
      </fieldset>
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="outline" className="max-md:h-11" onClick={onCancel}>Cancel</Button>
        <Button type="button" className="max-md:h-11" data-testid="review-approve" disabled={busy} onClick={() => onApprove(tools)}>{approveLabel}</Button>
      </div>
    </div>
  )
}
