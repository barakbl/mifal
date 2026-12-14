import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Loader2Icon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { ResponsiveModal } from '@/components/responsive-modal'
import { api, qk } from '@/lib/api/client'
import type { DailyItem } from '@/lib/api/types'

/** The board picker of "Create ticket": the board (default: the first active one) and the title, then confirm. */
export function TicketPicker({ repo, item, open, onOpenChange, pending, error, onConfirm }: {
  repo: string
  item: DailyItem
  open: boolean
  onOpenChange: (open: boolean) => void
  pending: boolean
  error: string | null
  onConfirm: (board: string | null, title: string) => void
}) {
  const boards = useQuery({ queryKey: qk.workflows(repo), queryFn: () => api.listWorkflows(repo), enabled: open })
  const active = (boards.data ?? []).filter((w) => w.meta.active_version != null)
  const [board, setBoard] = useState('')
  const [title, setTitle] = useState(item.title)
  useEffect(() => { if (open) { setTitle(item.title); setBoard('') } }, [open, item.title])
  const chosen = board && active.some((w) => w.meta.id === board) ? board : active[0]?.meta.id ?? ''
  const items = active.map((w) => ({ value: w.meta.id, label: w.meta.name }))
  const blank = !title.trim()
  return (
    <ResponsiveModal open={open} onOpenChange={onOpenChange} title="Create a ticket" description="Nothing is created until you confirm.">
      <form
        className="space-y-4"
        onSubmit={(e) => { e.preventDefault(); if (!blank) onConfirm(chosen || null, title.trim()) }}
      >
        <div className="space-y-1">
          <Label htmlFor="daily-board" className="text-sm font-medium">Board</Label>
          {boards.isPending ? (
            <p className="text-sm text-muted-foreground" aria-busy="true">Loading boards…</p>
          ) : boards.isError ? (
            <div role="alert" className="flex flex-wrap items-center gap-2 text-sm text-destructive">
              Could not load the boards.
              <Button type="button" variant="outline" size="sm" className="max-md:h-11" disabled={boards.isFetching} onClick={() => void boards.refetch()}>Retry</Button>
            </div>
          ) : active.length === 0 ? (
            <p className="text-sm text-muted-foreground">No board is active yet; the server will refuse until one is.</p>
          ) : (
            <Select value={chosen} items={items} onValueChange={(v) => setBoard(v as string)}>
              <SelectTrigger id="daily-board" data-testid="daily-board" className="h-10 w-full max-md:h-11">
                <SelectValue />
              </SelectTrigger>
              <SelectContent alignItemWithTrigger={false}>
                {active.map((w) => <SelectItem key={w.meta.id} value={w.meta.id} className="min-h-11 md:min-h-0">{w.meta.name}</SelectItem>)}
              </SelectContent>
            </Select>
          )}
        </div>
        <label className="block text-sm font-medium">
          Title
          <Input className="mt-1 max-md:h-11" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} data-testid="daily-ticket-title" />
        </label>
        {error && <p role="alert" className="text-sm text-destructive" data-testid="daily-ticket-error">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" className="max-md:h-11" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button type="submit" className="max-md:h-11" disabled={pending || blank || boards.isPending || boards.isError}>
            {pending && <Loader2Icon className="animate-spin" />} Create ticket
          </Button>
        </div>
      </form>
    </ResponsiveModal>
  )
}
