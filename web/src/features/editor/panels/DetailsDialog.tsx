import { useEffect, useState } from 'react'
import { Loader2 } from 'lucide-react'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { WorkflowTypeIcon } from '@/lib/workflow-style'
import { useWorkflowTypes } from '../lib/queries'
import { usePersistence } from '../persistence'

const NAME_MAX = 80
const DESC_MAX = 200
const BACKLOG_ITEMS = [
  { value: 'labeled', label: 'Only claimed tickets' },
  { value: 'all', label: 'Also open unclaimed issues' },
]

/** Name, description, type and backlog: workflow meta, not versioned, so it saves immediately. */
export function DetailsDialog() {
  const p = usePersistence()
  const types = useWorkflowTypes().data ?? []
  const open = p.detailsOpen
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [type, setType] = useState('')
  const [backlog, setBacklog] = useState<'labeled' | 'all'>('labeled')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (open) {
      setName(p.meta.name)
      setDescription(p.meta.description)
      setType(p.meta.type)
      setBacklog(p.meta.backlog ?? 'labeled')
      setBusy(false)
      setError(null)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const trimmedName = name.trim()
  const trimmedDesc = description.trim().replace(/\s*\n\s*/g, ' ')
  const valid = trimmedName.length >= 1 && trimmedName.length <= NAME_MAX && trimmedDesc.length >= 1 && trimmedDesc.length <= DESC_MAX
  const unchanged = trimmedName === p.meta.name && trimmedDesc === p.meta.description && type === p.meta.type && backlog === (p.meta.backlog ?? 'labeled')

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!valid || busy) return
    if (unchanged) return p.setDetailsOpen(false)
    setBusy(true)
    setError(null)
    const r = await p.saveMeta({
      ...(trimmedName !== p.meta.name && { name: trimmedName }),
      ...(trimmedDesc !== p.meta.description && { description: trimmedDesc }),
      ...(type !== p.meta.type && { type }),
      ...(backlog !== (p.meta.backlog ?? 'labeled') && { backlog }),
    })
    setBusy(false)
    if (r.ok) p.setDetailsOpen(false)
    else setError(r.error)
  }

  const items = types.map((t) => ({ value: t.id, label: t.name }))
  const known = types.some((t) => t.id === type)
  const allItems = known || !type ? items : [...items, { value: type, label: type }]

  return (
    <ResponsiveModal
      open={open}
      onOpenChange={(o) => !busy && p.setDetailsOpen(o)}
      title="Workflow details"
      description="Saved immediately. Details are not part of a version."
    >
      <form onSubmit={submit} data-testid="details-dialog" className="grid gap-4">
        <div className="grid gap-1.5">
          <label htmlFor="wf-name" className="text-xs font-medium text-muted-foreground">Name</label>
          <Input
            id="wf-name"
            data-testid="details-name"
            value={name}
            maxLength={NAME_MAX}
            autoComplete="off"
            className="h-10 md:h-8"
            onChange={(e) => setName(e.target.value)}
          />
          <p className="font-mono text-[11px] text-muted-foreground">id: {p.id} (fixed)</p>
        </div>
        <div className="grid gap-1.5">
          <label htmlFor="wf-desc" className="text-xs font-medium text-muted-foreground">Description</label>
          <Textarea
            id="wf-desc"
            data-testid="details-description"
            value={description}
            maxLength={DESC_MAX}
            rows={2}
            placeholder="What does this workflow do? One line."
            onChange={(e) => setDescription(e.target.value)}
          />
        </div>
        <div className="grid gap-1.5">
          <label htmlFor="wf-type" className="text-xs font-medium text-muted-foreground">Type</label>
          <Select value={type} items={allItems} onValueChange={(v) => setType(v as string)}>
            <SelectTrigger id="wf-type" data-testid="details-type" className="h-10 w-full md:h-8">
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {types.map((t) => (
                <SelectItem key={t.id} value={t.id} className="min-h-11 md:min-h-0">
                  <WorkflowTypeIcon type={t} /> {t.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="grid gap-1.5">
          <label htmlFor="wf-backlog" className="text-xs font-medium text-muted-foreground">Backlog</label>
          <Select value={backlog} items={BACKLOG_ITEMS} onValueChange={(v) => setBacklog(v as 'labeled' | 'all')}>
            <SelectTrigger id="wf-backlog" data-testid="details-backlog" className="h-10 w-full md:h-8">
              <SelectValue />
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {BACKLOG_ITEMS.map((i) => (
                <SelectItem key={i.value} value={i.value} className="min-h-11 md:min-h-0">{i.label}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p className="text-[11px] text-muted-foreground" data-testid="details-backlog-help">
            Only claimed tickets: the board's Backlog lists just the tickets claimed for this workflow. Also open unclaimed
            issues: it also lists open issues nobody has claimed. The filter labels narrow that list and apply only with
            this option; they can't be edited here yet.
          </p>
        </div>
        {error && <p role="alert" className="text-xs text-destructive">{error}</p>}
        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button type="button" variant="ghost" className="max-md:h-11" disabled={busy} onClick={() => p.setDetailsOpen(false)}>Cancel</Button>
          <Button type="submit" data-testid="details-save" className="max-md:h-11" disabled={!valid || busy || unchanged}>
            {busy && <Loader2 className="animate-spin" />}
            Save
          </Button>
        </div>
      </form>
    </ResponsiveModal>
  )
}
