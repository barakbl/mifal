import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Loader2Icon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { ResponsiveModal } from '@/components/responsive-modal'
import { api, qk } from '@/lib/api/client'
import type { DailyItem } from '@/lib/api/types'

const FIELD = 'h-10 w-full rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 max-md:h-11'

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
  useEffect(() => { if (open) setTitle(item.title) }, [open, item.title])
  const chosen = board && active.some((w) => w.meta.id === board) ? board : active[0]?.meta.id ?? ''
  const blank = !title.trim()
  return (
    <ResponsiveModal open={open} onOpenChange={onOpenChange} title="Create a ticket" description="Nothing is created until you confirm.">
      <form
        className="space-y-4"
        onSubmit={(e) => { e.preventDefault(); if (!blank) onConfirm(chosen || null, title.trim()) }}
      >
        <label className="block text-sm font-medium">
          Board
          {boards.isPending ? (
            <p className="mt-1 text-sm font-normal text-muted-foreground" aria-busy="true">Loading boards…</p>
          ) : boards.isError ? (
            <p role="alert" className="mt-1 text-sm font-normal text-destructive">Could not load the boards; the ticket goes on the first active one.</p>
          ) : active.length === 0 ? (
            <p className="mt-1 text-sm font-normal text-muted-foreground">No board is active yet; the server will refuse until one is.</p>
          ) : (
            <select className={`${FIELD} mt-1 font-normal`} value={chosen} onChange={(e) => setBoard(e.target.value)} data-testid="daily-board">
              {active.map((w) => <option key={w.meta.id} value={w.meta.id}>{w.meta.name}</option>)}
            </select>
          )}
        </label>
        <label className="block text-sm font-medium">
          Title
          <Input className="mt-1 max-md:h-11" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} data-testid="daily-ticket-title" />
        </label>
        {error && <p role="alert" className="text-sm text-destructive" data-testid="daily-ticket-error">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" className="max-md:h-11" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button type="submit" className="max-md:h-11" disabled={pending || blank}>
            {pending && <Loader2Icon className="animate-spin" />} Create ticket
          </Button>
        </div>
      </form>
    </ResponsiveModal>
  )
}
