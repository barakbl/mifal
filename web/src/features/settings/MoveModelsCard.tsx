import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRightIcon, LoaderCircleIcon } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { api, qk } from '@/lib/api/client'
import { friendlyModel } from '@/lib/models'

/** "3 agents still use <old model>" with **Move to <new>** (#1349). The dialog lists what changes before it changes; only
 *  the model line moves. Hidden when nothing uses an older model, so a second click is not possible. */
export function MoveModelsCard({ repo }: { repo: string }) {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const view = useQuery({ queryKey: qk.modelMove(repo), queryFn: () => api.getModelMove(repo) })
  const move = useMutation({
    mutationFn: () => api.applyModelMove(repo),
    onSuccess: (done) => {
      setOpen(false)
      toast.success(done.count === 0 ? 'Nothing was left to move.' : `Moved ${done.count} ${done.count === 1 ? 'place' : 'places'} to ${done.target}.`)
      void qc.invalidateQueries({ queryKey: qk.modelMove(repo) })
      void qc.invalidateQueries({ queryKey: ['repo', repo] })
    },
    onError: (e) => toast.error(e instanceof Error ? e.message : 'Could not move the models.'),
  })
  const data = view.data
  if (!data || data.count === 0) return null
  const version = friendlyModel(data.items[0]?.to).split(' ').slice(1).join(' ')
  return (
    <div data-testid="move-models" className="flex flex-col gap-3 rounded-lg border border-brand/30 bg-brand/5 p-3 sm:flex-row sm:items-center sm:justify-between">
      <div className="min-w-0 text-sm">
        <p data-testid="move-models-summary" className="font-medium">{data.summary}</p>
        <p className="text-xs text-muted-foreground">New defaults use {data.target}. What you changed stays until you move it.</p>
      </div>
      <Button data-testid="move-models-open" className="max-md:h-11" onClick={() => setOpen(true)}>Move to {version}</Button>
      <AlertDialog open={open} onOpenChange={(o) => { if (!move.isPending) setOpen(o) }}>
        <AlertDialogContent data-testid="move-models-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Move to {data.target}?</AlertDialogTitle>
            <AlertDialogDescription>Only the model line changes. Nothing else in these files or settings is touched.</AlertDialogDescription>
          </AlertDialogHeader>
          <ul data-testid="move-models-list" className="flex max-h-64 min-w-0 flex-col gap-1.5 overflow-y-auto text-sm">
            {data.items.map((i, n) => (
              <li key={`${i.where}-${n}`} className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5 rounded-md bg-muted/50 px-2.5 py-1.5">
                <span className="min-w-0 break-words font-medium">{i.where}</span>
                <span className="flex items-center gap-1 text-xs text-muted-foreground">
                  {friendlyModel(i.from_)} <ArrowRightIcon className="size-3" aria-hidden /> {friendlyModel(i.to)}
                </span>
              </li>
            ))}
          </ul>
          <AlertDialogFooter>
            <AlertDialogCancel className="max-md:h-11" disabled={move.isPending}>Cancel</AlertDialogCancel>
            <AlertDialogAction data-testid="move-models-confirm" className="max-md:h-11" disabled={move.isPending} onClick={(e) => { e.preventDefault(); move.mutate() }}>
              {move.isPending ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : null}Move {data.count === 1 ? 'it' : `all ${data.count}`}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
