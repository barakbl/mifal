import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import {
  ArrowLeft, CircleAlert, CircleCheck, Copy, Keyboard, LayoutDashboard, Map as MapIcon, MoreHorizontal,
  Power, Redo2, Save, SaveAll, TriangleAlert, Trash2, Undo2, Undo as RevertIcon,
} from 'lucide-react'
import { ThemeToggle } from '@/components/theme-toggle'
import { Button, buttonVariants } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuShortcut, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { Logo } from '@/components/logo'
import { RepoSwitcher } from '@/components/repo-switcher'
import { repoPath, useRepoId } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useEditorActions } from '../actions'
import { useEditor } from '../lib/context'
import { MOD_LABEL, useIsMobile } from '../lib/hooks'
import { useIssues } from '../lib/queries'
import { useEditorUi } from '../lib/ui-store'
import { useEditorActivation } from '../activation'
import { usePersistence, type SaveStatus } from '../persistence'
import { countIssues } from '../model/validation'

function Tip({ label, shortcut, children }: { label: string; shortcut?: string; children: React.ReactElement }) {
  return (
    <Tooltip>
      <TooltipTrigger render={children} />
      <TooltipContent>
        {label}
        {shortcut && <span className="ml-1 text-background/70">{shortcut}</span>}
      </TooltipContent>
    </Tooltip>
  )
}

function useNow(active: boolean, ms = 5000) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    setNow(Date.now())
    const t = window.setInterval(() => setNow(Date.now()), ms)
    return () => window.clearInterval(t)
  }, [active, ms])
  return now
}

function ago(t: number, now: number) {
  const s = Math.max(0, Math.round((now - t) / 1000))
  if (s < 5) return 'just now'
  if (s < 60) return `${s - (s % 5)}s ago`
  const m = Math.floor(s / 60)
  return m < 60 ? `${m}m ago` : `${Math.floor(m / 60)}h ago`
}

export function SaveStatusText({ className }: { className?: string }) {
  const p = usePersistence()
  const now = useNow(p.status === 'draft' && p.draftAt != null)
  const text = p.status === 'draft' && p.draftAt != null ? `${p.statusText} ${ago(p.draftAt, now)}` : p.statusText
  const tone: Record<SaveStatus, string> = {
    saved: 'text-muted-foreground',
    saving: 'text-muted-foreground',
    draft: 'text-muted-foreground',
    dirty: 'text-foreground',
    error: 'text-destructive',
    offline: 'text-destructive',
  }
  return (
    <>
      <span
        data-testid="save-status"
        data-status={p.status}
        className={cn('inline-flex max-w-full min-w-0 items-center gap-1.5 text-xs whitespace-nowrap', tone[p.status], className)}
      >
        <span
          aria-hidden
          className={cn(
            'size-1.5 shrink-0 rounded-full',
            p.status === 'saved' && 'bg-node-start',
            p.status === 'draft' && 'bg-muted-foreground',
            p.status === 'dirty' && 'bg-node-check',
            p.status === 'saving' && 'animate-pulse bg-muted-foreground',
            (p.status === 'error' || p.status === 'offline') && 'bg-destructive',
          )}
        />
        <span className="truncate">{text}</span>
      </span>
      {/* announced politely to assistive tech, independent of visual layout */}
      <span role="status" aria-live="polite" className="sr-only">{p.statusText}</span>
    </>
  )
}

export function ValidationPill() {
  const { issues } = useIssues()
  const open = useEditorUi((s) => s.validationOpen)
  const set = useEditorUi((s) => s.set)
  const { errors, warnings } = countIssues(issues)
  const ok = errors + warnings === 0
  return (
    <button
      type="button"
      data-testid="validation-pill"
      data-errors={errors}
      data-warnings={warnings}
      aria-expanded={open}
      aria-controls="validation-panel"
      aria-label={ok ? 'No problems' : `${errors} errors, ${warnings} warnings. Show problems`}
      onClick={() => set({ validationOpen: !open })}
      className={cn(
        'inline-flex h-8 shrink-0 items-center gap-2 rounded-full border px-2.5 text-xs font-medium tabular-nums outline-none transition-colors max-md:h-11 max-md:min-w-11 max-md:justify-center',
        'hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50',
        open && 'bg-muted',
      )}
    >
      {ok ? (
        <>
          <CircleCheck className="size-4 text-node-start" aria-hidden />
          <span className="max-md:sr-only">Valid</span>
        </>
      ) : (
        <>
          {errors > 0 && (
            <span className="inline-flex items-center gap-1 text-destructive">
              <CircleAlert className="size-4" aria-hidden />
              {errors}
              <span className="max-md:sr-only">{errors === 1 ? 'error' : 'errors'}</span>
            </span>
          )}
          {warnings > 0 && (
            <span className="inline-flex items-center gap-1 text-node-check">
              <TriangleAlert className="size-4" aria-hidden />
              {warnings}
              <span className="max-md:sr-only">{warnings === 1 ? 'warning' : 'warnings'}</span>
            </span>
          )}
        </>
      )}
    </button>
  )
}

export function TopBar() {
  const repo = useRepoId()
  const p = usePersistence()
  const actions = useEditorActions()
  const isMobile = useIsMobile()
  const canUndo = useEditor((s) => s.past.length > 0)
  const canRedo = useEditor((s) => s.future.length > 0)
  const minimap = useEditorUi((s) => s.minimap)
  const ibtn = 'max-md:size-11'
  const activation = useEditorActivation()

  const undo = (
    <Tip label="Undo" shortcut={`${MOD_LABEL}Z`}>
      <Button variant="ghost" size="icon" data-testid="undo-button" aria-label="Undo" disabled={!canUndo} onClick={actions.undo} className={ibtn}><Undo2 /></Button>
    </Tip>
  )
  const redo = (
    <Tip label="Redo" shortcut={`${MOD_LABEL}⇧Z`}>
      <Button variant="ghost" size="icon" data-testid="redo-button" aria-label="Redo" disabled={!canRedo} onClick={actions.redo} className={ibtn}><Redo2 /></Button>
    </Tip>
  )
  const saveBtn = (
    <Tip label="Save" shortcut={`${MOD_LABEL}S`}>
      <Button
        data-testid="save-button"
        aria-label="Save"
        onClick={() => void p.save()}
        disabled={p.status === 'saving' || (!p.dirty && p.status !== 'error')}
        className={cn(isMobile ? 'size-11' : 'px-3')}
        size={isMobile ? 'icon' : 'default'}
      >
        <Save />
        <span className="max-md:sr-only">Save</span>
      </Button>
    </Tip>
  )

  return (
    <header className="flex h-14 shrink-0 items-center gap-1 border-b bg-background px-2 md:h-12 md:gap-1.5 md:px-3" data-testid="editor-topbar">
      <Tip label="Back to factories">
        <Link to={repoPath(repo, '/factories')} onClick={(e) => { e.preventDefault(); p.go(repoPath(repo, '/factories')) }} aria-label="Back to factories" data-testid="back-button" className={cn(buttonVariants({ variant: 'ghost', size: 'icon' }), ibtn)}>
          <ArrowLeft />
        </Link>
      </Tip>
      <Link to="/" onClick={(e) => { e.preventDefault(); p.go('/') }} aria-label="mifal: all repos" className="hidden items-center rounded-md px-1 outline-none focus-visible:ring-3 focus-visible:ring-ring/50 md:flex">
        <Logo />
      </Link>
      <RepoSwitcher className="hidden h-8 max-w-48 md:inline-flex" />
      <span aria-hidden className="hidden text-muted-foreground/50 md:inline">/</span>
      <Link to={repoPath(repo, '/factories')} onClick={(e) => { e.preventDefault(); p.go(repoPath(repo, '/factories')) }} data-testid="breadcrumb-factories" className="hidden rounded-md px-1 text-[13px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 md:inline">
        Factories
      </Link>
      <span aria-hidden className="hidden text-muted-foreground/50 md:inline">/</span>
      <div className="flex min-w-0 flex-1 items-baseline gap-3 max-md:flex-col max-md:items-start max-md:gap-0 md:flex-none">
        <div className="flex min-w-0 items-center gap-2">
          <h1 data-testid="factory-name" className="max-w-[40vw] truncate font-mono text-[13px] font-medium max-md:max-w-full md:max-w-xs">{p.name}</h1>
          {activation.isActive && (
            <span
              data-testid="active-badge"
              className="inline-flex h-5 shrink-0 items-center gap-1 rounded-full bg-status-ok/12 px-2 text-[11px] font-medium text-status-ok ring-1 ring-inset ring-status-ok/25"
            >
              <CircleCheck className="size-3" aria-hidden /> Active
            </span>
          )}
        </div>
        <SaveStatusText className="max-md:text-[11px]" />
      </div>
      <div className="hidden flex-1 md:block" />

      <ValidationPill />
      {undo}
      {!isMobile && redo}
      {!isMobile && (
        <Tip label="Auto-layout" shortcut={`${MOD_LABEL}⇧L`}>
          <Button variant="ghost" size="icon" data-testid="autolayout-button" aria-label="Auto-layout" onClick={() => void actions.autoLayout()}><LayoutDashboard /></Button>
        </Tip>
      )}
      {!isMobile && (
        <Button variant="outline" data-testid="save-as-button" onClick={() => p.setSaveAsOpen('saveas')}>
          <SaveAll /> Save as…
        </Button>
      )}
      {saveBtn}

      <DropdownMenu>
        <DropdownMenuTrigger render={<Button variant="ghost" size="icon" data-testid="overflow-menu" aria-label="More actions" className={ibtn} />}>
          <MoreHorizontal />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-60 min-w-56">
          {activation.known && (
            activation.isActive ? (
              <DropdownMenuItem disabled className="min-h-11 md:min-h-0"><CircleCheck /> Active factory</DropdownMenuItem>
            ) : (
              <DropdownMenuItem data-testid="set-active-menu" className="min-h-11 md:min-h-0" disabled={activation.pending} onClick={activation.request}><Power /> Set as active</DropdownMenuItem>
            )
          )}
          {isMobile && (
            <>
              <DropdownMenuItem data-testid="redo-button" className="min-h-11" disabled={!canRedo} onClick={actions.redo}><Redo2 /> Redo</DropdownMenuItem>
              <DropdownMenuItem data-testid="autolayout-button" className="min-h-11" onClick={() => void actions.autoLayout()}><LayoutDashboard /> Auto-layout</DropdownMenuItem>
              <DropdownMenuItem className="min-h-11" onClick={() => p.setSaveAsOpen('saveas')}><SaveAll /> Save as…</DropdownMenuItem>
              <DropdownMenuSeparator />
            </>
          )}
          <DropdownMenuItem className="min-h-11 md:min-h-0" onClick={() => p.setSaveAsOpen('duplicate')}><Copy /> Duplicate factory…</DropdownMenuItem>
          <DropdownMenuItem className="min-h-11 md:min-h-0" disabled={!p.dirty} onClick={() => p.setConfirmDiscardOpen(true)}><RevertIcon /> Discard draft</DropdownMenuItem>
          {!isMobile && (
            <DropdownMenuItem onClick={actions.toggleMinimap}><MapIcon /> {minimap ? 'Hide' : 'Show'} minimap</DropdownMenuItem>
          )}
          <DropdownMenuItem className="min-h-11 md:min-h-0" onClick={actions.showShortcuts}><Keyboard /> Keyboard shortcuts <DropdownMenuShortcut>?</DropdownMenuShortcut></DropdownMenuItem>
          {isMobile && (
            <div className="flex min-h-11 items-center justify-between rounded-md px-1.5 text-sm">
              Theme <ThemeToggle />
            </div>
          )}
          <DropdownMenuSeparator />
          <DropdownMenuItem variant="destructive" className="min-h-11 md:min-h-0" onClick={() => p.setConfirmDeleteOpen(true)}><Trash2 /> Delete factory…</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {!isMobile && <ThemeToggle />}
    </header>
  )
}
