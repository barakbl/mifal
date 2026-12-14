import { useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import type { NetScope, NetView } from '@/lib/api/types'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { runningIssue, useNets, useStartNet } from './hooks'

const SCOPES: { id: NetScope; title: string; hint: string }[] = [
  { id: 'repo', title: 'Whole repo', hint: 'Every surface of the repo' },
  { id: 'paths', title: 'Paths', hint: 'Only the files or folders you list' },
  { id: 'area', title: 'An area', hint: 'A named part of the repo, like “billing”' },
]

export const splitPaths = (text: string) => text.split(/[\n,]/).map((p) => p.trim()).filter(Boolean)

/** "Build safety net": whole repo by default (R1), paths or an area (R2), or the link to the net already running (R3). */
export function NetDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const repo = useRepoId()
  const navigate = useNavigate()
  const { data: nets } = useNets()
  const [scope, setScope] = useState<NetScope>('repo')
  const [paths, setPaths] = useState('')
  const [area, setArea] = useState('')
  const start = useStartNet((net: NetView) => navigate(repoPath(repo, `/net/${net.issue}`)))
  const running = nets?.find((n) => n.state !== 'failed' && n.state !== 'closed')?.issue ?? runningIssue(start.error)
  const radios = useRef(new Map<NetScope, HTMLButtonElement>())
  const onRadioKey = (e: React.KeyboardEvent) => {
    const step = e.key === 'ArrowDown' || e.key === 'ArrowRight' ? 1 : e.key === 'ArrowUp' || e.key === 'ArrowLeft' ? -1 : 0
    if (!step) return
    e.preventDefault()
    const next = SCOPES[(SCOPES.findIndex((s) => s.id === scope) + step + SCOPES.length) % SCOPES.length].id
    setScope(next)
    radios.current.get(next)?.focus()
  }
  const list = splitPaths(paths)
  const missing = (scope === 'paths' && list.length === 0) || (scope === 'area' && !area.trim())

  return (
    <Dialog open={open} onOpenChange={(o) => !o && !start.isPending && onClose()}>
      <DialogContent data-testid="net-dialog" className="max-h-[90dvh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Build safety net</DialogTitle>
          <DialogDescription>
            Black-box end-to-end tests that pin what the repo does today, so later changes cannot break it unseen.
          </DialogDescription>
        </DialogHeader>
        {running != null ? (
          <div role="status" data-testid="net-running" className="rounded-xl border bg-muted/40 p-4 text-sm">
            A safety net is already running: <Link className="font-medium text-primary underline-offset-4 hover:underline touch-target-inline" to={repoPath(repo, `/net/${running}`)} onClick={onClose}>#{running}</Link>.
            <p className="mt-1 text-muted-foreground">One net runs per repo at a time, until it is closed. Open it to follow it.</p>
          </div>
        ) : (
          <div className="grid gap-4">
            <div role="radiogroup" aria-label="Scope" onKeyDown={onRadioKey} className="grid gap-2">
              {SCOPES.map((s) => (
                <button
                  key={s.id} type="button" role="radio" aria-checked={scope === s.id} tabIndex={scope === s.id ? 0 : -1} ref={(el) => { if (el) radios.current.set(s.id, el); else radios.current.delete(s.id) }} data-testid={`scope-${s.id}`}
                  onClick={() => setScope(s.id)}
                  className={cn('flex min-h-11 flex-col rounded-xl border px-4 py-2 text-left transition-colors outline-none hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring',
                    scope === s.id && 'border-primary bg-primary/5')}
                >
                  <span className="text-sm font-medium">{s.title}</span>
                  <span className="text-xs text-muted-foreground">{s.hint}</span>
                </button>
              ))}
            </div>
            {scope === 'paths' && (
              <label className="grid gap-1.5 text-sm font-medium">Paths, one per line
                <Textarea data-testid="net-paths" value={paths} onChange={(e) => setPaths(e.target.value)} placeholder={'server/src/api\nweb/src/features/board'} rows={4} />
              </label>
            )}
            {scope === 'area' && (
              <label className="grid gap-1.5 text-sm font-medium">Area
                <Input data-testid="net-area" value={area} onChange={(e) => setArea(e.target.value)} placeholder="billing" className="max-md:h-11" />
              </label>
            )}
            <p className="text-sm text-muted-foreground" data-testid="net-harness-note">
              The first net also builds the harness (the Playwright runner and its fixtures); every later net reuses it.
            </p>
            {start.error && runningIssue(start.error) == null && (
              <p role="alert" className="text-sm text-destructive">{start.error.message}</p>
            )}
          </div>
        )}
        <DialogFooter>
          <Button variant="outline" className="max-md:h-11" onClick={onClose} disabled={start.isPending}>Cancel</Button>
          {running == null && (
            <Button
              className="max-md:h-11" data-testid="net-start" disabled={missing || start.isPending}
              onClick={() => start.mutate({ scope, ...(scope === 'paths' ? { paths: list } : {}), ...(scope === 'area' ? { area: area.trim() } : {}) })}
            >
              {start.isPending ? 'Starting…' : 'Build safety net'}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
