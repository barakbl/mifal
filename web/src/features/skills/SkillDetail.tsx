import { Hint } from '@/components/hint'
import { FileIcon, FolderIcon, RefreshCwIcon, Trash2Icon, UndoIcon } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { LoadError } from '@/features/settings/layout'
import { MarkdownPreview, splitFrontmatter } from '@/features/editor/inspector/MarkdownPreview'
import { MAX_SKILL_BUDGET_USD, SKILL_DOES, SKILL_LABEL_MAX, type SkillDetail as SkillDetailData, type SkillDoes, type SkillExtraTool, type SkillFile, type SkillVersion } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { EnableReviewDialogBody } from './EnableReviewDialog'
import { useApproveSkill, useCheckSkillUpdates, useDeleteSkill, useRollbackSkill, useSkill, useSkillUpdateStatus, useSkillUpdatesOn, useUpdateSkill } from './hooks'
import { TldrStyleControl } from './TldrStyleControl'
import { SKILL_ICONS, SkillIcon } from './SkillIcon'
import { RiskBadges, sourceText } from './SkillList'
import { UpdateReview } from './UpdateReview'

interface TreeNode { name: string; size?: number; children: Map<string, TreeNode> }

function buildTree(files: SkillFile[]): TreeNode {
  const root: TreeNode = { name: '', children: new Map() }
  for (const f of files) {
    let node = root
    const parts = f.path.split('/')
    parts.forEach((part, i) => {
      let next = node.children.get(part)
      if (!next) { next = { name: part, children: new Map() }; node.children.set(part, next) }
      if (i === parts.length - 1) next.size = f.size
      node = next
    })
  }
  return root
}

function size(n: number): string {
  return n < 1024 ? `${n} B` : n < 1024 * 1024 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`
}

function Tree({ node }: { node: TreeNode }) {
  const entries = [...node.children.values()].sort((a, b) => Number(b.size == null) - Number(a.size == null) || a.name.localeCompare(b.name))
  return (
    <ul className="space-y-0.5">
      {entries.map((e) => (
        <li key={e.name}>
          <div className="flex items-center gap-1.5 py-0.5 text-sm">
            {e.size == null ? <FolderIcon aria-hidden className="size-3.5 shrink-0 text-muted-foreground" /> : <FileIcon aria-hidden className="size-3.5 shrink-0 text-muted-foreground" />}
            <span className="min-w-0 truncate font-mono text-xs">{e.name}</span>
            {e.size != null && <span className="ml-auto shrink-0 pl-2 text-xs tabular-nums text-muted-foreground">{size(e.size)}</span>}
          </div>
          {e.size == null && <div className="ml-2 border-l pl-3"><Tree node={e} /></div>}
        </li>
      ))}
    </ul>
  )
}

function Field({ label, htmlFor, hint, children }: { label: string; htmlFor?: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={htmlFor} className="text-sm font-medium">{label}</label>
      {children}
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  )
}

/** The manual update check of one skill, and the way into its review. Only while the skill_updates setting is on. */
function UpdateSection({ skill, onReview }: { skill: SkillDetailData; onReview: () => void }) {
  const check = useCheckSkillUpdates()
  const status = useSkillUpdateStatus()[skill.id]
  const [checkedAt, setCheckedAt] = useState<Date | null>(null)
  return (
    <section aria-labelledby="skill-update-h" className="space-y-2" data-testid="skill-update-section">
      <h3 id="skill-update-h" className="text-sm font-medium">Updates</h3>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" variant="outline" className="max-md:h-11" disabled={check.isPending} onClick={() => check.mutate([skill.id], { onSuccess: () => setCheckedAt(new Date()) })} data-testid="skill-check-update">
          <RefreshCwIcon className={cn(check.isPending && 'animate-spin')} /> {check.isPending ? 'Checking…' : 'Check for updates'}
        </Button>
        {status?.status === 'available' && (
          <>
            <Badge data-testid="skill-update-available">Update available</Badge>
            <Button type="button" className="max-md:h-11" onClick={onReview} data-testid="skill-review-update">Review update</Button>
          </>
        )}
        {status?.status === 'up_to_date' && <span className="text-sm text-muted-foreground" data-testid="skill-up-to-date">Up to date{checkedAt ? ` · checked ${checkedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : ''}</span>}
        {status?.status === 'error' && <span role="alert" className="text-sm text-destructive" data-testid="skill-update-failed">{status.error ?? 'The check failed.'}</span>}
      </div>
    </section>
  )
}

/** The saved versions: which one chats run, which one is current, and a Rollback for the others. */
function VersionsSection({ skill, onApprove }: { skill: SkillDetailData; onApprove: () => void }) {
  const rollback = useRollbackSkill(skill.id)
  const [confirm, setConfirm] = useState<number | null>(null)
  const ahead = skill.approved_version != null && skill.approved_version !== skill.current_version
  const label = (v: SkillVersion) => `Version ${v.version}`
  return (
    <section aria-labelledby="skill-versions-h" className="space-y-2" data-testid="skill-versions">
      <h3 id="skill-versions-h" className="text-sm font-medium">Versions</h3>
      {ahead && (
        <div role="status" className="flex flex-wrap items-center gap-2 rounded-lg border border-status-warn/40 bg-status-warn/10 p-3 text-sm" data-testid="skill-needs-approval-note">
          <span className="min-w-0 flex-1">Chats keep using v{skill.approved_version} until you approve v{skill.current_version}.</span>
          <Button type="button" className="max-md:h-11" onClick={onApprove} data-testid="skill-approve-update">Approve update</Button>
        </div>
      )}
      <ul className="divide-y rounded-lg border">
        {[...skill.versions].reverse().map((v) => (
          <li key={v.version} className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm" data-testid="skill-version-row">
            <span className="font-medium">{label(v)}</span>
            <Hint text={v.pin}><span className="font-mono text-xs text-muted-foreground">{v.pin.slice(0, 10)}</span></Hint>
            {v.current && <Badge variant="secondary">Current</Badge>}
            {v.approved && <Badge variant="outline" className="border-status-ok/40 text-status-ok-text">Chats use this</Badge>}
            {!v.current && (
              confirm === v.version ? (
                <span className="ml-auto flex items-center gap-1">
                  <Button type="button" size="sm" className="max-md:h-11" disabled={rollback.isPending} data-testid="skill-rollback-confirm" onClick={() => rollback.mutate(v.version, { onSettled: () => setConfirm(null) })}>Roll back</Button>
                  <Button type="button" size="sm" variant="ghost" className="max-md:h-11" onClick={() => setConfirm(null)}>Cancel</Button>
                </span>
              ) : (
                <Button type="button" size="sm" variant="outline" className="ml-auto max-md:h-11" data-testid="skill-rollback" aria-label={`Roll back to ${label(v)}`} onClick={() => setConfirm(v.version)}>
                  <UndoIcon /> Roll back
                </Button>
              )
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}

function Editor({ skill, onDeleted, updatesOn, onReview, onApprove, onOpenWhereActive }: { skill: SkillDetailData; onDeleted: () => void; updatesOn: boolean; onReview: () => void; onApprove: () => void; onOpenWhereActive?: () => void }) {
  const update = useUpdateSkill(skill.id)
  const del = useDeleteSkill()
  const [label, setLabel] = useState(skill.label)
  const [icon, setIcon] = useState(skill.icon)
  const [purpose, setPurpose] = useState(skill.purpose)
  const [when, setWhen] = useState(skill.when_to_use)
  const [does, setDoes] = useState<string[]>(skill.does)
  const [risks, setRisks] = useState(skill.risks.join('\n'))
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [budget, setBudget] = useState(String(skill.budget_usd))
  const riskList = risks.split('\n').map((r) => r.trim()).filter(Boolean)
  const iconOk = /^[a-z0-9]+(-[a-z0-9]+)*$/.test(icon)
  const labelOk = label.trim().length > 0 && label.length <= SKILL_LABEL_MAX
  const budgetNum = Number(budget)
  const budgetOk = !updatesOn || (budget.trim() !== '' && Number.isFinite(budgetNum) && budgetNum > 0 && budgetNum <= MAX_SKILL_BUDGET_USD)
  const budgetDirty = updatesOn && budgetOk && budgetNum !== skill.budget_usd
  const dirty = budgetDirty || label !== skill.label || icon !== skill.icon || purpose !== skill.purpose || when !== skill.when_to_use
    || does.join('|') !== skill.does.join('|') || riskList.join('|') !== skill.risks.join('|')
  const toggleDoes = (d: string) => setDoes((cur) => (cur.includes(d) ? cur.filter((x) => x !== d) : [...cur, d]))
  const tree = useMemo(() => buildTree(skill.files), [skill.files])
  const { body } = useMemo(() => splitFrontmatter(skill.skill_md), [skill.skill_md])

  return (
    <div className="space-y-6 outline-none" tabIndex={-1} data-testid="skill-detail">
      <div className="flex items-start gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-muted"><SkillIcon name={icon} className="size-5" /></span>
        <div className="min-w-0">
          <p className="font-medium break-words">{skill.name}</p>
          <p className="text-xs break-all text-muted-foreground" data-testid="skill-source">{sourceText(skill)}{skill.source.ref ? ` @ ${skill.source.ref}` : ''}</p>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {skill.builtin ? 'Built in' : `Version ${skill.current_version}`}
            {skill.pin && <> · <Hint text={skill.pin}><span className="font-mono">{skill.pin.slice(0, 10)}</span></Hint></>}
            {!skill.builtin && ` · ${skill.active ? 'Active' : 'Inactive'}`}
          </p>
        </div>
      </div>

      {skill.id === 'tldr' && <TldrStyleControl onOpenWhereActive={onOpenWhereActive} />}

      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          update.mutate({ label: label.trim(), icon, purpose, when_to_use: when, does: does as SkillDoes[], risks: riskList, ...(budgetDirty ? { budget_usd: budgetNum } : {}) })
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Label" htmlFor="skill-label" hint={`${label.length}/${SKILL_LABEL_MAX} characters`}>
            <Input id="skill-label" value={label} maxLength={SKILL_LABEL_MAX} onChange={(e) => setLabel(e.target.value)} className="max-md:h-11" aria-invalid={!labelOk} />
          </Field>
          <Field
            label="Icon" htmlFor="skill-icon"
            hint={iconOk && !(icon in SKILL_ICONS) ? 'Unknown icon, shown as sparkles' : `A lucide icon name, e.g. file-text`}
          >
            <Input id="skill-icon" value={icon} maxLength={40} onChange={(e) => setIcon(e.target.value.toLowerCase())} className="max-md:h-11" aria-invalid={!iconOk} />
          </Field>
        </div>
        <Field label="What it is for" htmlFor="skill-purpose">
          <Textarea id="skill-purpose" value={purpose} maxLength={600} rows={3} onChange={(e) => setPurpose(e.target.value)} />
        </Field>
        <Field label="When to use it" htmlFor="skill-when">
          <Textarea id="skill-when" value={when} maxLength={600} rows={2} onChange={(e) => setWhen(e.target.value)} />
        </Field>
        <fieldset className="space-y-1.5">
          <legend className="text-sm font-medium">What it does</legend>
          <div className="flex flex-wrap gap-2">
            {SKILL_DOES.map((d) => (
              <button
                key={d} type="button" aria-pressed={does.includes(d)} onClick={() => toggleDoes(d)}
                className={cn('rounded-full border px-3 py-1 text-xs outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50 ',
                  does.includes(d) ? 'border-brand bg-brand/10 text-foreground' : 'text-muted-foreground hover:bg-muted')}
              >
                {d}
              </button>
            ))}
          </div>
        </fieldset>
        {updatesOn && (
          <Field label="Budget per turn (USD)" htmlFor="skill-budget" hint={`A turn that reaches this cap stops and says so in the chat. Up to $${MAX_SKILL_BUDGET_USD}.`}>
            <Input id="skill-budget" inputMode="decimal" autoComplete="off" value={budget} onChange={(e) => setBudget(e.target.value)} className="max-md:h-11 sm:max-w-40" aria-invalid={!budgetOk} />
          </Field>
        )}
        <Field label="Risk flags" htmlFor="skill-risks" hint="One per line. Review these before you rely on the skill.">
          <Textarea id="skill-risks" value={risks} rows={3} onChange={(e) => setRisks(e.target.value)} />
        </Field>
        {riskList.length > 0 && <div className="flex flex-wrap gap-1.5"><RiskBadges risks={riskList} max={20} /></div>}
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" className="max-md:h-11" disabled={!dirty || !labelOk || !iconOk || !budgetOk || update.isPending}>
            {update.isPending ? 'Saving…' : 'Save'}
          </Button>
          {!skill.builtin && (
            confirmDelete ? (
              <>
                <Button type="button" variant="destructive" className="max-md:h-11" disabled={del.isPending} onClick={() => del.mutate(skill.id, { onSuccess: onDeleted })}>
                  <Trash2Icon /> {del.isPending ? 'Deleting…' : 'Delete for good'}
                </Button>
                <Button type="button" variant="ghost" className="max-md:h-11" onClick={() => setConfirmDelete(false)}>Keep it</Button>
              </>
            ) : (
              <Button type="button" variant="outline" className="max-md:h-11" onClick={() => setConfirmDelete(true)}>
                <Trash2Icon /> Delete
              </Button>
            )
          )}
        </div>
      </form>

      {updatesOn && !skill.builtin && <UpdateSection skill={skill} onReview={onReview} />}
      {updatesOn && !skill.builtin && <VersionsSection skill={skill} onApprove={onApprove} />}

      {skill.builtin && (
        <p className="rounded-lg bg-muted p-3 text-sm text-muted-foreground" data-testid="skill-builtin-note">
          Built in: its prompt ships with mifal and cannot be deleted.
        </p>
      )}
      {!skill.builtin && (
        <section aria-labelledby="skill-files-h" className="space-y-2">
          <h3 id="skill-files-h" className="text-sm font-medium">Files ({skill.files.length})</h3>
          <div className="max-h-56 overflow-y-auto rounded-lg border p-3" data-testid="skill-files">
            {skill.files.length === 0 ? <p className="text-sm text-muted-foreground">The snapshot has no files.</p> : <Tree node={tree} />}
          </div>
        </section>
      )}
      {skill.skill_md && (
        <section aria-labelledby="skill-md-h" className="space-y-2">
          <h3 id="skill-md-h" className="text-sm font-medium">SKILL.md</h3>
          <div className="max-h-96 overflow-y-auto rounded-lg border p-4" data-testid="skill-md"><MarkdownPreview source={body} /></div>
        </section>
      )}
    </div>
  )
}

type View = 'detail' | 'update' | 'approve'

/** The detail of one skill: the editable summary, the files and the SKILL.md. Keyed by id and version by the caller.
 * `initialView`: open straight on the update review. `onOpenWhereActive`: how the TL;DR skill's "Where active" link leaves the detail. */
export function SkillDetail({ id, onDeleted, initialView = 'detail', onOpenWhereActive }: { id: string; onDeleted: () => void; initialView?: 'detail' | 'update'; onOpenWhereActive?: () => void }) {
  const query = useSkill(id)
  const updatesOn = useSkillUpdatesOn()
  const approve = useApproveSkill()
  const [view, setView] = useState<View>(initialView)
  const root = useRef<HTMLDivElement>(null)
  const opener = useRef<HTMLElement | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const prev = useRef<View>(initialView)
  const go = (next: View) => {
    if (view === 'detail' && next !== 'detail') opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
    setView(next)
  }
  // Moving between the views moves focus: into the review's heading, and back to the button that opened it.
  useEffect(() => {
    const was = prev.current
    prev.current = view
    if (view !== 'detail') heading.current?.focus()
    else if (was !== 'detail') {
      const back = opener.current?.isConnected ? opener.current
        : root.current?.querySelector<HTMLElement>('[data-testid="skill-review-update"], [data-testid="skill-approve-update"]')
          ?? root.current?.querySelector<HTMLElement>('[data-testid="skill-detail"]')
      back?.focus()
    }
  }, [view, query.isPending])
  if (query.isError) return <LoadError title="Could not load the skill" error={query.error} onRetry={() => void query.refetch()} retrying={query.isFetching} testId="skill-error" />
  if (query.isPending) return <div className="space-y-3" aria-busy="true" aria-label="Loading the skill"><Skeleton className="h-10 w-2/3" /><Skeleton className="h-40 w-full" /></div>
  const skill = query.data
  const editor = <Editor key={`${skill.id}-${skill.current_version}`} skill={skill} onDeleted={onDeleted} updatesOn={updatesOn} onReview={() => go('update')} onApprove={() => go('approve')} onOpenWhereActive={onOpenWhereActive} />
  // The editor stays mounted (hidden) while a review is open, so unsaved edits survive Cancel.
  return (
    <div ref={root}>
      <div hidden={view !== 'detail'}>{editor}</div>
      {view === 'update' && <UpdateReview skillId={skill.id} label={skill.label} headingRef={heading} onClose={() => go('detail')} />}
      {view === 'approve' && (
        <EnableReviewDialogBody
          skill={skill} busy={approve.isPending} onCancel={() => go('detail')} approveLabel={`Approve v${skill.current_version}`}
          initialTools={skill.allowed_tools as SkillExtraTool[]} headingRef={heading} heading={`Approve v${skill.current_version} of ${skill.label}`}
          onApprove={(tools) => approve.mutate({ id: skill.id, body: { allowed_tools: tools, version: skill.current_version } }, {
            onSuccess: () => { toast.success(`Version ${skill.current_version} approved`); go('detail') },
          })}
        />
      )}
    </div>
  )
}
