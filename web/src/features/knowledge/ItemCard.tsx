import { useEffect, useRef, useState } from 'react'
import {
  BookMarkedIcon, CheckIcon, ExternalLinkIcon, FileTextIcon, GitPullRequestIcon, LoaderCircleIcon, PencilIcon, TriangleAlertIcon, XIcon,
} from 'lucide-react'
import { Link } from 'react-router'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Kbd } from '@/components/ui/kbd'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { MarkdownPreview } from '@/features/editor/inspector/MarkdownPreview'
import {
  CLAUDE_MD_SECTIONS, type KnowledgeDestination, type KnowledgeItem, type KnowledgeView, type MemoryType, type UpdateKnowledgeRequest,
} from '@/lib/api/types'
import { formatRelative } from '@/lib/format-run'
import { useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { DEFAULT_SECTION, DESTINATIONS, isDecidable, isEditable, isRejectable, MEMORY_TYPES, sourceLabel, sourcePath } from './lib'
import { Segmented } from './Segmented'

export interface ItemCardProps {
  item: KnowledgeItem
  view: KnowledgeView
  selected: boolean
  editing: boolean
  /** an approve/reject/update for this item is in flight */
  busy?: boolean
  onSelect: () => void
  onEditing: (on: boolean) => void
  onUpdate: (patch: UpdateKnowledgeRequest) => void
  onApprove: () => void
  onReject: () => void
}

function StatusChip({ item }: { item: KnowledgeItem }) {
  const tone: Record<string, string> = {
    applied: 'bg-status-ok/10 text-status-ok ring-status-ok/25',
    approved: 'bg-brand/10 text-brand ring-brand/25',
    rejected: 'bg-muted text-muted-foreground ring-border',
    failed: 'bg-status-fail/10 text-status-fail ring-status-fail/25',
  }
  if (item.status === 'pending') return null
  const label = item.status === 'approved' ? 'Approved' : item.status === 'applied' ? 'Applied' : item.status === 'rejected' ? 'Rejected' : 'Failed'
  return <span data-testid="item-status" className={cn('inline-flex h-5 items-center rounded-full px-2 text-[11px] font-medium ring-1 ring-inset', tone[item.status])}>{label}</span>
}

function EditForm({ item, onCancel, onSave }: { item: KnowledgeItem; onCancel: () => void; onSave: (patch: UpdateKnowledgeRequest) => void }) {
  const [title, setTitle] = useState(item.title)
  const [body, setBody] = useState(item.body_md)
  const ref = useRef<HTMLInputElement>(null)
  useEffect(() => { ref.current?.focus() }, [])
  const valid = title.trim() !== '' && body.trim() !== ''
  const dirty = title !== item.title || body !== item.body_md
  const save = () => {
    if (!valid) return
    if (dirty) onSave({ title: title.trim(), body_md: body })
    else onCancel()
  }
  const keys = (e: React.KeyboardEvent) => {
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onCancel() }
    else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); save() }
  }
  return (
    <form onSubmit={(e) => { e.preventDefault(); save() }} onKeyDown={keys} data-testid="item-edit" className="space-y-2.5">
      <div>
        <label htmlFor={`t-${item.id}`} className="mb-1 block text-xs font-medium text-muted-foreground">Title</label>
        <Input id={`t-${item.id}`} ref={ref} value={title} onChange={(e) => setTitle(e.target.value)} aria-invalid={!title.trim() || undefined} className="h-10 md:h-9" data-testid="edit-title" />
      </div>
      <div>
        <label htmlFor={`b-${item.id}`} className="mb-1 block text-xs font-medium text-muted-foreground">Note (markdown)</label>
        <Textarea id={`b-${item.id}`} value={body} onChange={(e) => setBody(e.target.value)} rows={5} aria-invalid={!body.trim() || undefined} className="min-h-28 font-mono text-[13px] leading-relaxed" data-testid="edit-body" />
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" size="sm" className="max-md:h-10" disabled={!valid} data-testid="edit-save">Save</Button>
        <Button type="button" size="sm" variant="ghost" className="max-md:h-10" onClick={onCancel} data-testid="edit-cancel">Cancel</Button>
        <span className="ml-auto hidden text-xs text-muted-foreground sm:inline"><Kbd>Esc</Kbd> cancels</span>
      </div>
    </form>
  )
}

function SectionSelect({ item, onUpdate, disabled }: { item: KnowledgeItem; onUpdate: (p: UpdateKnowledgeRequest) => void; disabled: boolean }) {
  const value = item.section ?? DEFAULT_SECTION
  const sections: string[] = [...CLAUDE_MD_SECTIONS]
  if (!sections.includes(value)) sections.push(value)
  return (
    <Select value={value} items={sections.map((s) => ({ value: s, label: s }))} disabled={disabled} onValueChange={(v) => onUpdate({ section: v as string })}>
      <SelectTrigger aria-label="CLAUDE.md section" data-testid="item-section" className="h-10 w-full sm:h-8 sm:w-44">
        <SelectValue />
      </SelectTrigger>
      <SelectContent alignItemWithTrigger={false}>
        {sections.map((s) => <SelectItem key={s} value={s} className="min-h-11 md:min-h-0">{s}</SelectItem>)}
      </SelectContent>
    </Select>
  )
}

function TypeSelect({ item, onUpdate, disabled }: { item: KnowledgeItem; onUpdate: (p: UpdateKnowledgeRequest) => void; disabled: boolean }) {
  return (
    <Select value={item.memory_type} items={MEMORY_TYPES.map((t) => ({ value: t.value, label: t.label }))} disabled={disabled} onValueChange={(v) => onUpdate({ memory_type: v as MemoryType })}>
      <SelectTrigger aria-label="Memory type" data-testid="item-type" className="h-10 w-full sm:h-8 sm:w-44">
        <SelectValue />
      </SelectTrigger>
      <SelectContent alignItemWithTrigger={false}>
        {MEMORY_TYPES.map((t) => (
          <SelectItem key={t.value} value={t.value} className="min-h-11 md:min-h-0">
            {t.label}<span className="ml-2 text-xs text-muted-foreground">{t.help}</span>
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

export function ItemCard({ item, view, selected, editing, busy, onSelect, onEditing, onUpdate, onApprove, onReject }: ItemCardProps) {
  const repo = useRepoId()
  const editable = isEditable(item)
  const decidable = isDecidable(item)
  const rejectable = isRejectable(item)
  const isDraft = item.kind === 'claude_md_draft'
  const dest = item.destination
  const flipped = item.suggested_destination !== dest
  const settled = !editable
  const setDest = (d: KnowledgeDestination) => d !== dest && onUpdate({ destination: d, ...(d === 'claude_md' && !item.section ? { section: DEFAULT_SECTION } : {}) })
  return (
    <article
      id={`item-${item.id}`}
      data-testid={`item-${item.id}`}
      data-selected={selected || undefined}
      data-status={item.status}
      aria-labelledby={`title-${item.id}`}
      onClick={onSelect}
      onFocusCapture={onSelect}
      className={cn(
        'rounded-xl border bg-card shadow-[var(--shadow-card)] transition-shadow',
        selected && 'border-brand/50 ring-2 ring-brand/20',
        settled && !selected && 'bg-card/60',
      )}
    >
      <div className="space-y-3 p-4 sm:p-5">
        <header className="flex flex-wrap items-start gap-x-3 gap-y-1.5">
          <h3 id={`title-${item.id}`} className={cn('min-w-0 flex-1 basis-60 text-[15px] font-semibold leading-snug tracking-tight', item.status === 'rejected' && 'text-muted-foreground line-through decoration-muted-foreground/50')}>
            {item.title}
          </h3>
          <div className="flex shrink-0 flex-wrap items-center gap-1.5">
            {isDraft && <Badge variant="outline" className="gap-1"><FileTextIcon /> CLAUDE.md draft</Badge>}
            <StatusChip item={item} />
            <span className="text-xs text-muted-foreground" title={item.created_at}>{formatRelative(item.created_at)}</span>
          </div>
        </header>

        {editing ? (
          <EditForm item={item} onCancel={() => onEditing(false)} onSave={(p) => { onUpdate(p); onEditing(false) }} />
        ) : (
          <div data-testid="item-body" className="min-w-0 break-words"><MarkdownPreview source={item.body_md} /></div>
        )}

        {editable && !isDraft && (
          <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
            <Segmented<KnowledgeDestination>
              label="Destination"
              testId="item-dest"
              value={dest}
              onChange={setDest}
              options={DESTINATIONS}
              disabled={busy}
            />
            {dest === 'claude_md' ? <SectionSelect item={item} onUpdate={onUpdate} disabled={!!busy} /> : <TypeSelect item={item} onUpdate={onUpdate} disabled={!!busy} />}
            {flipped && <span data-testid="item-flipped" className="text-xs text-muted-foreground">Agent suggested {item.suggested_destination === 'claude_md' ? 'CLAUDE.md' : 'Memory'}</span>}
          </div>
        )}
        {settled && (
          <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
            {dest === 'claude_md' ? <FileTextIcon className="size-3.5" aria-hidden /> : <BookMarkedIcon className="size-3.5" aria-hidden />}
            {dest === 'claude_md' ? `CLAUDE.md · ${item.section ?? DEFAULT_SECTION}` : `Memory · ${item.memory_type}`}
            {item.status === 'applied' && item.pr && (
              <a href={item.pr.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-foreground underline underline-offset-2">
                <GitPullRequestIcon className="size-3.5" aria-hidden />PR #{item.pr.number}<ExternalLinkIcon className="size-3" aria-hidden />
              </a>
            )}
            {item.status === 'applied' && !item.pr && item.applied_ref && <span className="font-mono">{item.applied_ref}</span>}
            {item.decided_at && <span>· {item.status === 'rejected' ? 'rejected' : 'decided'} {formatRelative(item.decided_at)}</span>}
          </p>
        )}

        {editable && dest === 'claude_md' && view.repo_public === true && (
          <div role="note" data-testid="public-warning" className="flex items-start gap-2 rounded-lg bg-status-warn/10 px-3 py-2 text-xs leading-relaxed ring-1 ring-status-warn/30 ring-inset">
            <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0 text-status-warn" aria-hidden />
            <p><strong className="font-medium">This repo is public.</strong> <span className="text-muted-foreground">CLAUDE.md is committed, so anyone can read it. Keep secrets, internal hosts and private details out, or choose Memory.</span></p>
          </div>
        )}

        {item.error && (
          <p role="alert" data-testid="item-error" className="flex items-start gap-2 rounded-lg bg-status-fail/8 px-3 py-2 text-xs leading-relaxed text-foreground ring-1 ring-status-fail/25 ring-inset">
            <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0 text-status-fail" aria-hidden />
            <span className="min-w-0 break-words">{item.error}</span>
          </p>
        )}

        <footer className="flex flex-wrap items-center gap-x-4 gap-y-2.5">
          {item.source && (
            <Link to={sourcePath(repo, item.source)} data-testid="item-source" className="inline-flex min-w-0 max-w-full items-center gap-1 text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline" title={item.source.issue_title ?? undefined}>
              <span className="truncate">From {sourceLabel(item.source)}</span>
            </Link>
          )}
          <div className="ml-auto flex w-full flex-wrap items-center gap-2 sm:w-auto">
            {editable && !editing && (
              <Button type="button" size="sm" variant="ghost" className="max-md:h-10 max-md:flex-1" onClick={() => onEditing(true)} data-testid="item-edit-btn" aria-keyshortcuts="e" disabled={busy}>
                <PencilIcon /> Edit <Kbd className="max-md:hidden">E</Kbd>
              </Button>
            )}
            {rejectable && (
              <Button type="button" size="sm" variant="outline" className="max-md:h-10 max-md:flex-1" onClick={onReject} data-testid="item-reject" aria-keyshortcuts="x" disabled={busy}>
                <XIcon /> Reject <Kbd className="max-md:hidden">X</Kbd>
              </Button>
            )}
            {decidable && (
              <Button type="button" size="sm" className="max-md:h-10 max-md:flex-1" onClick={onApprove} data-testid="item-approve" aria-keyshortcuts="a" disabled={busy}>
                {busy ? <LoaderCircleIcon className="animate-spin" /> : <CheckIcon />} {item.status === 'failed' ? 'Retry' : 'Approve'} <Kbd className="max-md:hidden bg-primary-foreground/15 text-primary-foreground">A</Kbd>
              </Button>
            )}
          </div>
        </footer>
      </div>
    </article>
  )
}
