import { useEffect, useState } from 'react'
import { Link } from 'react-router'
import {
  ArrowLeft, CircleAlert, CircleCheck, Home, Keyboard, KanbanSquare, LayoutDashboard, Map as MapIcon, MessageSquare, MoreHorizontal,
  Power, Redo2, Settings2, TriangleAlert, Undo2, Undo as RevertIcon, Upload,
} from 'lucide-react'
import { ThemeToggle } from '@/components/theme-toggle'
import { Button, buttonVariants } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuShortcut, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { Logo } from '@/components/logo'
import { RepoSwitcher } from '@/components/repo-switcher'
import { repoPath, useRepoId, workflowBoardPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { useEditorActions } from '../actions'
import { useEditor } from '../lib/context'
import { MOD_LABEL, useIsMobile, useMediaQuery } from '../lib/hooks'
import { useIssues } from '../lib/queries'
import { useEditorUi } from '../lib/ui-store'
import { useView } from '../lib/context'
import { useWorkflowType } from '../lib/queries'
import { WorkflowTypeIcon } from '@/lib/workflow-style'
import { VersionMenu } from './VersionMenu'
import { useLabOn } from '@/features/lab/toggle'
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
  const labOn = useLabOn() === true
  const { readOnly } = useView()
  const actions = useEditorActions()
  // Below xl the bar does not hold the board link, redo, auto-layout and the theme switch beside the title (44 px each on a touch screen,
  // they ran past the right edge at 951 px, and Publish with them): they go into "More actions", as on a phone.
  const compact = useMediaQuery('(max-width: 1279px)')
  const isMobile = useIsMobile()
  const canUndo = useEditor((s) => s.past.length > 0)
  const canRedo = useEditor((s) => s.future.length > 0)
  const minimap = useEditorUi((s) => s.minimap)
  const chatOpen = useEditorUi((s) => s.chatOpen)
  const setUi = useEditorUi((s) => s.set)
  const type = useWorkflowType(p.meta.type)
  const ibtn = 'max-md:size-11'
  const listPath = repoPath(repo, '/workflows')
  const boardPath = workflowBoardPath(repo, p.meta.id)
  const nothingToPublish = p.latestVersion != null && !p.hasDraft
  const latestInactive = p.latestVersion != null && p.activeVersion !== p.latestVersion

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
  const publishBtn = (
    <Tip label={nothingToPublish ? 'No changes to publish' : `Publish v${p.nextVersion}`} shortcut={`${MOD_LABEL}S`}>
      <Button
        data-testid="publish-button"
        aria-label={`Publish v${p.nextVersion}`}
        onClick={p.requestPublish}
        disabled={nothingToPublish || p.status === 'saving'}
        className={cn(compact ? 'size-11' : 'px-3')}
        size={compact ? 'icon' : 'default'}
      >
        <Upload />
        <span className={compact ? 'sr-only' : undefined}>Publish</span>
      </Button>
    </Tip>
  )

  return (
    <header
      // the status pill and the rounded corners of a phone: the bar starts below the top inset and keeps clear of the side insets.
      // On a phone the name and the version go on a second row: two 44 px rows do not fit in one 56 px bar.
      className="flex min-h-[calc(3.5rem+var(--safe-top))] shrink-0 flex-wrap items-center gap-1 border-b bg-background pt-(--safe-top) pr-[max(0.5rem,var(--safe-right))] pl-[max(0.5rem,var(--safe-left))] md:h-[calc(3rem+var(--safe-top))] md:min-h-0 md:flex-nowrap md:gap-1.5 md:pr-[max(0.75rem,var(--safe-right))] md:pl-[max(0.75rem,var(--safe-left))]"
      data-testid="editor-topbar"
    >
      <Tip label="Back to workflows">
        <Link to={listPath} onClick={(e) => { e.preventDefault(); p.go(listPath) }} aria-label="Back to workflows" data-testid="back-button" className={cn(buttonVariants({ variant: 'ghost', size: 'icon' }), ibtn)}>
          <ArrowLeft />
        </Link>
      </Tip>
      <Link to={labOn ? '/inbox' : '/'} onClick={(e) => { e.preventDefault(); p.go(labOn ? '/inbox' : '/') }} data-action={labOn ? 'home' : undefined} aria-label={labOn ? 'mifal: Inbox' : 'mifal: all repos'} className="hidden items-center rounded-md px-1 outline-none focus-visible:ring-3 focus-visible:ring-ring/50 xl:flex">
        <Logo />
      </Link>
      <RepoSwitcher className="hidden h-8 max-w-48 shrink-0 lg:inline-flex" />
      <span aria-hidden className="hidden text-muted-foreground/50 xl:inline">/</span>
      <Link to={listPath} onClick={(e) => { e.preventDefault(); p.go(listPath) }} data-testid="breadcrumb-workflows" className="hidden rounded-md px-1 text-[13px] text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 xl:inline">
        Workflows
      </Link>
      <span aria-hidden className="hidden text-muted-foreground/50 xl:inline">/</span>
      <div className="flex min-w-0 flex-1 items-center gap-3 max-md:order-last max-md:basis-full max-md:gap-1 md:flex-none">
        <button
          type="button"
          data-testid="workflow-details-button"
          aria-label={`${p.meta.name}: edit workflow details`}
          onClick={() => p.setDetailsOpen(true)}
          className="flex max-w-full min-w-0 items-center gap-1.5 rounded-md px-1 py-0.5 outline-none hover:bg-muted focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          <WorkflowTypeIcon type={type} />
          <h1 data-testid="workflow-name" className="max-w-[40vw] truncate text-[13px] font-medium max-md:max-w-full md:max-w-xs">{p.meta.name}</h1>
        </button>
        {/* max-w-full: the row would otherwise grow to its content and run under the validation pill instead of
            truncating the save status */}
        <div className="flex max-w-full min-w-0 items-center gap-2">
          <VersionMenu />
          {!readOnly && <SaveStatusText className="max-md:text-[11px]" />}
        </div>
      </div>
      <div className="flex-1" />

      {!compact && (
        <Tip label="Open board">
          <Link
            to={boardPath}
            onClick={(e) => { e.preventDefault(); p.go(boardPath) }}
            aria-label="Open board"
            data-testid="board-link"
            className={cn(buttonVariants({ variant: 'ghost', size: 'default' }), ibtn)}
          >
            <KanbanSquare />
            <span>Board</span>
          </Link>
        </Tip>
      )}
      <ValidationPill />
      {!readOnly && (
        <Tip label={chatOpen ? 'Close chat' : 'Chat about this workflow'}>
          <Button
            variant={chatOpen ? 'secondary' : 'ghost'}
            size="icon"
            data-testid="chat-button"
            aria-label="Chat about this workflow"
            aria-pressed={chatOpen}
            onClick={() => setUi({ chatOpen: !chatOpen })}
            className={ibtn}
          >
            <MessageSquare />
          </Button>
        </Tip>
      )}
      {!readOnly && undo}
      {!readOnly && !compact && redo}
      {!readOnly && !compact && (
        <Tip label="Auto-layout" shortcut={`${MOD_LABEL}⇧L`}>
          <Button variant="ghost" size="icon" data-testid="autolayout-button" aria-label="Auto-layout" onClick={() => void actions.autoLayout()}><LayoutDashboard /></Button>
        </Tip>
      )}
      {!readOnly && publishBtn}

      <DropdownMenu>
        <DropdownMenuTrigger render={<Button variant="ghost" size="icon" data-testid="overflow-menu" aria-label="More actions" className={ibtn} />}>
          <MoreHorizontal />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-60 min-w-56">
          <DropdownMenuItem data-testid="details-menu" className="min-h-11 md:min-h-0" onClick={() => p.setDetailsOpen(true)}><Settings2 /> Workflow details…</DropdownMenuItem>
          {compact && (
            <DropdownMenuItem data-testid="home-menu" className="min-h-11" onClick={() => p.go('/')}><Home /> All repos</DropdownMenuItem>
          )}
          {compact && (
            <DropdownMenuItem data-testid="board-menu" className="min-h-11" onClick={() => p.go(boardPath)}><KanbanSquare /> Open board</DropdownMenuItem>
          )}
          {!readOnly && latestInactive && p.latestVersion != null && (
            <DropdownMenuItem data-testid="activate-latest-menu" className="min-h-11 md:min-h-0" disabled={p.activating} onClick={() => void p.activateVersion(p.latestVersion!)}>
              <Power /> Activate v{p.latestVersion}
            </DropdownMenuItem>
          )}
          {!readOnly && compact && (
            <>
              <DropdownMenuItem data-testid="redo-menu" className="min-h-11" disabled={!canRedo} onClick={actions.redo}><Redo2 /> Redo</DropdownMenuItem>
              <DropdownMenuItem data-testid="autolayout-menu" className="min-h-11" onClick={() => void actions.autoLayout()}><LayoutDashboard /> Auto-layout</DropdownMenuItem>
              <DropdownMenuSeparator />
            </>
          )}
          {!readOnly && (
            <DropdownMenuItem data-testid="discard-menu" className="min-h-11 md:min-h-0" disabled={!p.hasDraft} onClick={() => p.setConfirmDiscardOpen(true)}><RevertIcon /> Discard draft</DropdownMenuItem>
          )}
          {!isMobile && (
            <DropdownMenuItem onClick={actions.toggleMinimap}><MapIcon /> {minimap ? 'Hide' : 'Show'} minimap</DropdownMenuItem>
          )}
          <DropdownMenuItem className="min-h-11 md:min-h-0" onClick={actions.showShortcuts}><Keyboard /> Keyboard shortcuts <DropdownMenuShortcut>?</DropdownMenuShortcut></DropdownMenuItem>
          {compact && (
            <div className="flex min-h-11 items-center justify-between rounded-md px-1.5 text-sm">
              Theme <ThemeToggle />
            </div>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      {!compact && <ThemeToggle />}
    </header>
  )
}
