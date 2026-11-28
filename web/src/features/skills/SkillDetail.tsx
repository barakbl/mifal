import { FileIcon, FolderIcon, Trash2Icon } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { LoadError } from '@/features/settings/layout'
import { MarkdownPreview, splitFrontmatter } from '@/features/editor/inspector/MarkdownPreview'
import { SKILL_DOES, SKILL_LABEL_MAX, type SkillDetail as SkillDetailData, type SkillDoes, type SkillFile } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useDeleteSkill, useSkill, useUpdateSkill } from './hooks'
import { SKILL_ICONS, SkillIcon } from './SkillIcon'
import { RiskBadges, sourceText } from './SkillList'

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

function Editor({ skill, onDeleted }: { skill: SkillDetailData; onDeleted: () => void }) {
  const update = useUpdateSkill(skill.id)
  const del = useDeleteSkill()
  const [label, setLabel] = useState(skill.label)
  const [icon, setIcon] = useState(skill.icon)
  const [purpose, setPurpose] = useState(skill.purpose)
  const [when, setWhen] = useState(skill.when_to_use)
  const [does, setDoes] = useState<string[]>(skill.does)
  const [risks, setRisks] = useState(skill.risks.join('\n'))
  const [confirmDelete, setConfirmDelete] = useState(false)
  const riskList = risks.split('\n').map((r) => r.trim()).filter(Boolean)
  const iconOk = /^[a-z0-9]+(-[a-z0-9]+)*$/.test(icon)
  const labelOk = label.trim().length > 0 && label.length <= SKILL_LABEL_MAX
  const dirty = label !== skill.label || icon !== skill.icon || purpose !== skill.purpose || when !== skill.when_to_use
    || does.join('|') !== skill.does.join('|') || riskList.join('|') !== skill.risks.join('|')
  const toggleDoes = (d: string) => setDoes((cur) => (cur.includes(d) ? cur.filter((x) => x !== d) : [...cur, d]))
  const tree = useMemo(() => buildTree(skill.files), [skill.files])
  const { body } = useMemo(() => splitFrontmatter(skill.skill_md), [skill.skill_md])

  return (
    <div className="space-y-6" data-testid="skill-detail">
      <div className="flex items-start gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-muted"><SkillIcon name={icon} className="size-5" /></span>
        <div className="min-w-0">
          <p className="font-medium break-words">{skill.name}</p>
          <p className="text-xs break-all text-muted-foreground" data-testid="skill-source">{sourceText(skill)}{skill.source.ref ? ` @ ${skill.source.ref}` : ''}</p>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {skill.builtin ? 'Built in' : `Version ${skill.current_version}`}
            {skill.pin && <> · <span className="font-mono" title={skill.pin}>{skill.pin.slice(0, 10)}</span></>}
            {' · Inactive'}
          </p>
        </div>
      </div>

      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          update.mutate({ label: label.trim(), icon, purpose, when_to_use: when, does: does as SkillDoes[], risks: riskList })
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
                className={cn('rounded-full border px-3 py-1 text-xs outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50 max-md:min-h-11',
                  does.includes(d) ? 'border-brand bg-brand/10 text-foreground' : 'text-muted-foreground hover:bg-muted')}
              >
                {d}
              </button>
            ))}
          </div>
        </fieldset>
        <Field label="Risk flags" htmlFor="skill-risks" hint="One per line. Review these before you rely on the skill.">
          <Textarea id="skill-risks" value={risks} rows={3} onChange={(e) => setRisks(e.target.value)} />
        </Field>
        {riskList.length > 0 && <div className="flex flex-wrap gap-1.5"><RiskBadges risks={riskList} max={20} /></div>}
        <div className="flex flex-wrap items-center gap-2">
          <Button type="submit" className="max-md:h-11" disabled={!dirty || !labelOk || !iconOk || update.isPending}>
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

/** The detail of one skill: the editable summary, the files and the SKILL.md. Keyed by id and version by the caller. */
export function SkillDetail({ id, onDeleted }: { id: string; onDeleted: () => void }) {
  const query = useSkill(id)
  if (query.isError) return <LoadError title="Could not load the skill" error={query.error} onRetry={() => void query.refetch()} retrying={query.isFetching} testId="skill-error" />
  if (query.isPending) return <div className="space-y-3" aria-busy="true" aria-label="Loading the skill"><Skeleton className="h-10 w-2/3" /><Skeleton className="h-40 w-full" /></div>
  return <Editor key={`${query.data.id}-${query.data.updated_at}`} skill={query.data} onDeleted={onDeleted} />
}
