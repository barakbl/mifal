import { Hint } from '@/components/hint'
import { useAutoFocus } from '@/hooks/use-mobile'
import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import {
  CircleCheckIcon, CircleXIcon, FolderGit2Icon, FolderIcon, InfoIcon, LoaderCircleIcon, TriangleAlertIcon,
} from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { api, qk } from '@/lib/api/client'
import type { PathEntry } from '@/lib/api/types'
import { repoPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { GithubMark } from './GithubMark'
import { isAddable, tildify } from './lib'

export function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value)
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms)
    return () => window.clearTimeout(t)
  }, [value, ms])
  return v
}

/** Debounced `fs/inspect` of a typed path. `pending` is true while the answer is for an older value. */
export function usePathInspection(path: string, delay = 300) {
  const trimmed = path.trim()
  const debounced = useDebounced(trimmed, delay)
  const q = useQuery({
    queryKey: qk.fsInspect(debounced),
    queryFn: () => api.inspectPath(debounced),
    enabled: debounced !== '',
    staleTime: 5_000,
    retry: false,
  })
  const settled = trimmed !== '' && debounced === trimmed
  return {
    inspection: settled ? q.data : undefined,
    pending: trimmed !== '' && (!settled || q.isFetching),
    error: settled && q.isError ? (q.error as Error).message : null,
    empty: trimmed === '',
  }
}

/* ------------------------------------------------------------------------------------------ */

interface PathFieldProps {
  value: string
  onChange: (v: string) => void
  id?: string
  autoFocus?: boolean
  invalid?: boolean
  describedBy?: string
  placeholder?: string
  /** data-testid of the input */
  testId?: string
  /** a suggestion was picked (Enter or click), not only completed: the value is final */
  onPick?: (v: string) => void
}

/** Path input with live directory autocomplete (↑↓ move, Tab/→ complete + "/", Enter pick, Esc close). */
export function PathField({ value, onChange, id, autoFocus, invalid, describedBy, placeholder = '~/dev/my-project', testId, onPick }: PathFieldProps) {
  const autoFocusOk = useAutoFocus()
  const uid = useId()
  const listId = `${uid}-list`
  const [focused, setFocused] = useState(false)
  const [dismissed, setDismissed] = useState(false)
  const [active, setActive] = useState(0)
  const blurTimer = useRef<number | undefined>(undefined)
  useEffect(() => () => window.clearTimeout(blurTimer.current), [])

  const prefix = useDebounced(value, 150)
  const q = useQuery({
    queryKey: qk.fsComplete(prefix),
    queryFn: () => api.completePath(prefix),
    enabled: prefix.trim() !== '',
    staleTime: 5_000,
    placeholderData: keepPreviousData,
    retry: false,
  })
  // `entries` match a prefix: drop the ones a newer keystroke already ruled out
  const typed = value.toLowerCase()
  const entries: PathEntry[] = value.trim() === '' ? [] : (q.data?.entries ?? []).filter(
    (e) => e.display.toLowerCase().startsWith(typed) || e.path.toLowerCase().startsWith(typed),
  )
  // nothing left to suggest once the value is exactly one of the folders (with or without the trailing "/")
  const bare = value.trim().replace(/(.)\/$/, '$1').toLowerCase()
  const exact = entries.some((e) => (e.display || e.path).toLowerCase() === bare || e.path.toLowerCase() === bare)
  const open = focused && !dismissed && entries.length > 0 && !exact
  const idx = Math.min(active, Math.max(0, entries.length - 1))
  const current = open ? entries[idx] : undefined

  const edit = (v: string) => {
    onChange(v)
    setDismissed(false)
    setActive(0)
  }
  const complete = (e: PathEntry) => {
    const d = e.display || e.path
    onChange(d.endsWith('/') ? d : `${d}/`)
    setDismissed(false)
    setActive(0)
  }
  const pick = (e: PathEntry) => {
    const v = (e.display || e.path).replace(/(.)\/$/, '$1')
    onChange(v)
    setDismissed(true)
    onPick?.(v)
  }

  const onKeyDown = (ev: KeyboardEvent<HTMLInputElement>) => {
    const el = ev.currentTarget
    if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
      if (entries.length === 0) return
      ev.preventDefault()
      if (!open) { setDismissed(false); return }
      const d = ev.key === 'ArrowDown' ? 1 : -1
      setActive((idx + d + entries.length) % entries.length)
    } else if (current && ((ev.key === 'Tab' && !ev.shiftKey) || (ev.key === 'ArrowRight' && el.selectionStart === value.length && el.selectionEnd === value.length))) {
      ev.preventDefault()
      complete(current)
    } else if (ev.key === 'Enter' && current) {
      ev.preventDefault()
      pick(current)
    } else if (ev.key === 'Escape' && open) {
      ev.preventDefault()
      ev.stopPropagation()
      // keep the surrounding dialog open: it listens for Escape on the document
      ev.nativeEvent.stopImmediatePropagation()
      setDismissed(true)
    }
  }

  return (
    <div className="grid grid-cols-1 gap-1.5">
      <div className="relative">
        <Input
          id={id}
          data-testid={testId}
          role="combobox"
          aria-expanded={open}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={current ? `${uid}-opt-${idx}` : undefined}
          aria-invalid={invalid || undefined}
          aria-describedby={describedBy}
          value={value}
          autoFocus={autoFocusOk && autoFocus}
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          placeholder={placeholder}
          onChange={(e) => edit(e.target.value)}
          onKeyDown={onKeyDown}
          onFocus={() => { window.clearTimeout(blurTimer.current); setFocused(true) }}
          // close a beat later: closing on mousedown shifts the layout under the pointer, so a click on a button
          // below the list (Cancel, Add) would land somewhere else
          onBlur={() => { blurTimer.current = window.setTimeout(() => setFocused(false), 200) }}
          className="h-10 pr-9 font-mono text-[15px] md:h-9 md:text-[13px]"
        />
        {q.isFetching && value.trim() !== '' && (
          <LoaderCircleIcon aria-hidden className="pointer-events-none absolute top-1/2 right-3 size-4 -translate-y-1/2 animate-spin text-muted-foreground" />
        )}
      </div>
      {open && (
        <ul
          id={listId}
          role="listbox"
          aria-label="Matching folders"
          data-testid="path-suggestions"
          className="max-h-48 overflow-y-auto rounded-lg border bg-popover p-1 shadow-[var(--shadow-card)]"
        >
          {entries.map((e, i) => (
            <li
              key={e.path}
              id={`${uid}-opt-${i}`}
              role="option"
              aria-selected={i === idx}
              data-testid="path-suggestion"
              // mousedown keeps focus in the input
              onMouseDown={(ev) => { ev.preventDefault(); pick(e) }}
              onMouseMove={() => i !== idx && setActive(i)}
              className={cn(
                'flex cursor-pointer items-center gap-2 rounded-md px-2 text-sm max-md:min-h-11 md:h-8',
                i === idx && 'bg-muted',
              )}
            >
              {e.is_git ? <FolderGit2Icon aria-hidden className="size-4 shrink-0 text-brand" /> : <FolderIcon aria-hidden className="size-4 shrink-0 text-muted-foreground" />}
              {/* the folder name: every suggestion shares the typed parent, so a long path would truncate to the
                  same prefix on each line */}
              <Hint text={e.display || e.path} className="min-w-0 flex-1"><span className="min-w-0 flex-1 truncate font-mono text-[13px]">{e.name}</span></Hint>
              {e.is_git && <span className="shrink-0 rounded-full bg-brand/10 px-1.5 text-[10px] font-medium text-brand">git</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------------------------------ */

function Line({ tone, icon: Icon, children, testId }: {
  tone: 'ok' | 'fail' | 'warn' | 'info'
  icon: typeof CircleCheckIcon
  children: React.ReactNode
  testId?: string
}) {
  const cls = { ok: 'text-status-ok-text', fail: 'text-status-fail-text', warn: 'text-status-warn-text', info: 'text-muted-foreground' }[tone]
  return (
    <li data-testid={testId} className="flex items-start gap-2 text-sm">
      <Icon aria-hidden className={cn('mt-0.5 size-4 shrink-0', cls)} />
      <span className="min-w-0 flex-1 break-words">{children}</span>
    </li>
  )
}

/** What mifal found at the typed path. Reserves its height while loading so the dialog does not jump. */
export function InspectionCard({ path, state, selfId, onUsePath, onNavigate }: {
  path: string
  state: ReturnType<typeof usePathInspection>
  /** relocating this repo: a conflict with itself is fine */
  selfId?: string
  onUsePath: (p: string) => void
  /** called when a link inside is followed (to close the dialog) */
  onNavigate?: () => void
}) {
  const { inspection: i, pending, error, empty } = state
  if (empty) {
    return (
      <p className="min-h-16 rounded-lg border border-dashed p-3 text-sm text-muted-foreground" data-testid="inspection-empty">
        Type the folder of a git repository. Tab completes folders.
      </p>
    )
  }
  if (!i) {
    if (error && !pending) {
      return (
        <div role="alert" className="min-h-16 rounded-lg border border-status-fail/30 bg-status-fail/8 p-3 text-sm text-status-fail-text">
          Couldn’t check that path: {error}
        </div>
      )
    }
    return (
      <div className="min-h-16 space-y-2 rounded-lg border p-3" aria-busy="true" aria-label="Checking path" data-testid="inspection-loading">
        <Skeleton className="h-4 w-1/2" /><Skeleton className="h-4 w-2/3" />
      </div>
    )
  }
  const selfConflict = !!selfId && i.conflict?.repo_id === selfId
  const conflict = !!i.conflict && !selfConflict
  const ok = isAddable(i, selfId)
  const gitRootOffer = i.git_root && i.git_root !== i.path ? i.git_root : null
  return (
    <div
      data-testid="inspection"
      data-ok={ok}
      aria-live="polite"
      className={cn('rounded-lg border p-3 transition-opacity', ok ? 'bg-muted/40' : 'border-status-fail/30 bg-status-fail/5', pending && 'opacity-60')}
    >
      <ul className="grid grid-cols-1 gap-2">
        {ok ? (
          <Line tone="ok" icon={CircleCheckIcon} testId="inspect-git">Git work tree <span className="font-mono text-xs text-muted-foreground">{tildify(i.path)}</span></Line>
        ) : conflict ? null /* said once, by the conflict line below (with a link to the repo) */ : (
          <Line tone="fail" icon={CircleXIcon} testId="inspect-error">
            {i.error ?? (!i.exists ? 'That folder does not exist.' : !i.is_dir ? 'That path is not a folder.' : 'That folder is not a git repository.')}
          </Line>
        )}
        {!ok && gitRootOffer && gitRootOffer !== path && (
          <li className="pl-6">
            <Button type="button" size="sm" variant="outline" data-testid="use-git-root" className="max-md:h-11" onClick={() => onUsePath(tildify(gitRootOffer))}>
              Use <span className="max-w-[16rem] truncate font-mono">{tildify(gitRootOffer)}</span>
            </Button>
          </li>
        )}
        {conflict && i.conflict && (
          <Line tone="fail" icon={TriangleAlertIcon} testId="inspect-conflict">
            {i.conflict.kind === 'path' ? 'This folder is already added as ' : 'This GitHub repository is already added as '}
            <Link to={repoPath(i.conflict.repo_id)} onClick={onNavigate} className="font-medium underline underline-offset-2 touch-target-inline">{i.conflict.repo_id}</Link>.
          </Line>
        )}
        {i.is_git && (i.github ? (
          <Line tone="info" icon={InfoIcon} testId="inspect-github">
            <span className="inline-flex items-center gap-1.5"><GithubMark className="size-3.5" /><span className="font-mono text-[13px]">{i.github}</span></span>
          </Line>
        ) : (
          <Line tone="info" icon={InfoIcon} testId="inspect-no-github">No GitHub remote — you can connect it later.</Line>
        ))}
        {ok && i.has_mifal && <Line tone="info" icon={InfoIcon} testId="inspect-has-mifal">Existing mifal data will be kept.</Line>}
      </ul>
    </div>
  )
}
