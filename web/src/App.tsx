import { lazy, Suspense } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createBrowserRouter, Outlet, RouterProvider, useLocation } from 'react-router'
import { CommandPalette } from '@/app/CommandPalette'
import { GlobalCommands } from '@/app/GlobalCommands'
import NotFound from '@/app/NotFound'
import { LegacyRedirect, LegacyWorkflowRedirect, RepoIndexRedirect, RepoLayout } from '@/app/RepoLayout'
import { ThemeProvider } from '@/app/theme'
import { MobileTabBar, TAB_BAR_PAD, hasOwnMobileChrome, isFocusView } from '@/components/mobile-tab-bar'
import { AuthorConfirm } from '@/features/owner/AuthorConfirm'
import { ConnectDialog } from '@/features/owner/ConnectDialog'
import { OwnerOffBanner } from '@/features/owner/OwnerOffBanner'
import { UpdateBanner } from '@/components/update-banner'
import { Toaster } from '@/components/ui/sonner'
import { TooltipProvider } from '@/components/ui/tooltip'
import { AttentionSignals } from '@/features/attention/AttentionSignals'
import { TriageSignals } from '@/features/triage/TriageSignals'
import { ActivationIssuesDialog, DeactivateDialog } from '@/features/workflows/activation'
import { ImportWorkflowDialog } from '@/features/workflows/ImportWorkflowDialog'
import { NewWorkflowDialog } from '@/features/workflows/NewWorkflowDialog'
import WorkflowsPage from '@/features/workflows/WorkflowsPage'
import { legacyWorkflowId } from '@/features/workflows/hooks'
import { AddRepoDialog } from '@/features/repos/AddRepoDialog'
import { RelocateRepoDialog } from '@/features/repos/RelocateRepoDialog'
import BoardPage from '@/features/board/BoardPage'
import { KnowledgeCommands } from '@/features/knowledge/KnowledgeCommands'
import { isPrintView } from '@/features/lab/print'
import { HttpError } from '@/lib/api/client'
import { useVisualViewport } from '@/hooks/use-visual-viewport'
import { useServerEvents } from '@/lib/api/events'
import { cn } from '@/lib/utils'

// The editor (React Flow, elkjs, …) is the bulk of the bundle: load it on demand.
const EditorPage = lazy(() => import('@/features/editor/EditorPage'))
const DesignStudioPage = lazy(() => import('@/features/design/DesignStudioPage'))
const FocusViewPage = lazy(() => import('@/features/design/FocusViewPage'))
const NetPage = lazy(() => import('@/features/net/NetPage'))
const SurveyPage = lazy(() => import('@/features/net/SurveyPage'))
const SurfaceMapPage = lazy(() => import('@/features/net/SurfaceMapPage'))
const FindingsPage = lazy(() => import('@/features/net/FindingsPage'))
const GaugesPage = lazy(() => import('@/features/net/GaugesPage'))
const RunPage = lazy(() => import('@/features/runs/RunPage'))
const OverviewPage = lazy(() => import('@/features/overview/OverviewPage'))
const RepoSettingsPage = lazy(() => import('@/features/settings/RepoSettingsPage'))
const FollowUpsPage = lazy(() => import('@/features/followups/FollowUpsPage'))
const IdeasPage = lazy(() => import('@/features/ideas/IdeasPage'))
const IdeaDetailPage = lazy(() => import('@/features/ideas/detail/IdeaDetailPage'))
const DailyPage = lazy(() => import('@/features/daily/DailyPage'))
const DeployPage = lazy(() => import('@/features/deploy/DeployPage'))
const DeploymentPage = lazy(() => import('@/features/deploy/DeploymentPage'))
const LogsPage = lazy(() => import('@/features/logs/LogsPage'))
const DailyStartPage = lazy(() => import('@/features/daily/DailyStartPage'))
const DailyLivePage = lazy(() => import('@/features/daily/DailyLivePage'))
const ChallengerPage = lazy(() => import('@/features/challenger/ChallengerPage'))
const LabPage = lazy(() => import('@/features/lab/LabPage'))
const RulingsPage = lazy(() => import('@/features/challenger/RulingsPage'))
const ChallengerBudgetPage = lazy(() => import('@/features/challenger/BudgetPage'))
const ManagerPage = lazy(() => import('@/features/manager/ManagerPage'))
const KnowledgePage = lazy(() => import('@/features/knowledge/KnowledgePage'))
const TicketTriagePage = lazy(() => import('@/features/triage/TicketTriagePage'))
const InboxPage = lazy(() => import('@/features/inbox/InboxPage'))
const TriagePage = lazy(() => import('@/features/triage/TriagePage'))
const RecentTriagePage = lazy(() => import('@/features/triage/RecentPage'))
const DashboardPage = lazy(() => import('@/features/dashboard/DashboardPage'))
const TimeReportPage = lazy(() => import('@/features/time/TimeReportPage'))
const TogglesPage = lazy(() => import('@/features/toggles/TogglesPage'))
const SkillsPage = lazy(() => import('@/features/skills/SkillsPage'))
const ConnectPage = lazy(() => import('@/features/owner/ConnectPage'))
const GlobalSettingsPage = lazy(() => import('@/features/settings/GlobalSettingsPage'))

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: false,
      retry: (count, err) => !(err instanceof HttpError && err.status < 500) && count < 1,
    },
  },
})

/** The print view of an experiment (the PDF) shows the page and nothing around it: no event stream, no signals, no tab bar. */
function RootLayout() {
  const { pathname, search } = useLocation()
  if (isPrintView(pathname, search)) return <Outlet />
  return <AppShell />
}

function AppShell() {
  useServerEvents()
  useVisualViewport()
  const { pathname } = useLocation()
  return (
    <>
      <AttentionSignals />
      <TriageSignals />
      {!isFocusView(pathname) && <UpdateBanner />}
      {!isFocusView(pathname) && <OwnerOffBanner />}
      {/* reserve room for the mobile tab bar (the editor has its own chrome) */}
      <div className={cn(!hasOwnMobileChrome(pathname) && TAB_BAR_PAD)}>
        <Outlet />
      </div>
      <MobileTabBar />
      <GlobalCommands />
      <KnowledgeCommands />
      <CommandPalette />
      <NewWorkflowDialog />
      <ImportWorkflowDialog />
      <ActivationIssuesDialog />
      <DeactivateDialog />
      <AddRepoDialog />
      <RelocateRepoDialog />
      <ConnectDialog />
      <AuthorConfirm />
    </>
  )
}

function PageFallback({ label }: { label: string }) {
  return <div className="min-h-dvh bg-background" aria-busy="true" aria-label={label} />
}

function EditorRoute() {
  return (
    <Suspense fallback={<div className="h-dvh bg-background" aria-busy="true" aria-label="Loading editor" />}>
      <EditorPage />
    </Suspense>
  )
}

// A data router, so the editor's unsaved-changes guard can use `useBlocker` for every navigation.
const router = createBrowserRouter([
  {
    element: <RootLayout />,
    children: [
      { path: '/', element: <Suspense fallback={<PageFallback label="Loading repos" />}><OverviewPage /></Suspense> },
      { path: '/connect', element: <Suspense fallback={<PageFallback label="Connecting" />}><ConnectPage /></Suspense> },
      { path: '/inbox', element: <Suspense fallback={<PageFallback label="Loading inbox" />}><InboxPage /></Suspense> },
      { path: '/triage', element: <Suspense fallback={<PageFallback label="Loading triage" />}><TriagePage /></Suspense> },
      { path: '/triage/recent', element: <Suspense fallback={<PageFallback label="Loading recently triaged" />}><RecentTriagePage /></Suspense> },
      { path: '/time', element: <Suspense fallback={<PageFallback label="Loading time report" />}><TimeReportPage /></Suspense> },
      { path: '/dashboard', element: <Suspense fallback={<PageFallback label="Loading dashboard" />}><DashboardPage /></Suspense> },
      { path: '/toggles', element: <Suspense fallback={<PageFallback label="Loading toggles" />}><TogglesPage /></Suspense> },
      { path: '/skills', element: <Suspense fallback={<PageFallback label="Loading skills" />}><SkillsPage /></Suspense> },
      {
        path: '/settings',
        element: <Suspense fallback={<PageFallback label="Loading settings" />}><GlobalSettingsPage /></Suspense>,
      },
      {
        path: '/r/:repo',
        element: <RepoLayout />,
        children: [
          { index: true, element: <RepoIndexRedirect /> },
          { path: 'w/:workflow', element: <BoardPage /> },
          { path: 'workflows', element: <WorkflowsPage /> },
          { path: 'workflows/:id', element: <EditorRoute /> },
          { path: 'factories', element: <LegacyWorkflowRedirect /> },
          { path: 'f/:name', element: <LegacyWorkflowRedirect /> },
          {
            path: 'runs/:ticket/:seq',
            element: <Suspense fallback={<PageFallback label="Loading run" />}><RunPage /></Suspense>,
          },
          {
            path: 'design/:issue',
            element: <Suspense fallback={<PageFallback label="Loading design studio" />}><DesignStudioPage /></Suspense>,
          },
          {
            path: 'design/:issue/view',
            element: <Suspense fallback={<PageFallback label="Loading demo" />}><FocusViewPage /></Suspense>,
          },
          { path: 'net', element: <Suspense fallback={<PageFallback label="Loading safety net" />}><NetPage /></Suspense> },
          { path: 'net/gauges', element: <Suspense fallback={<PageFallback label="Loading gauges" />}><GaugesPage /></Suspense> },
          { path: 'net/:issue/surface', element: <Suspense fallback={<PageFallback label="Loading surface map" />}><SurfaceMapPage /></Suspense> },
          { path: 'net/:issue/findings', element: <Suspense fallback={<PageFallback label="Loading findings" />}><FindingsPage /></Suspense> },
          { path: 'net/:issue', element: <Suspense fallback={<PageFallback label="Loading survey" />}><SurveyPage /></Suspense> },
          {
            path: 'triage/:number',
            element: <Suspense fallback={<PageFallback label="Loading ticket" />}><TicketTriagePage /></Suspense>,
          },
          {
            path: 'knowledge',
            element: <Suspense fallback={<PageFallback label="Loading knowledge" />}><KnowledgePage /></Suspense>,
          },
          {
            path: 'follow-ups',
            element: <Suspense fallback={<PageFallback label="Loading follow-ups" />}><FollowUpsPage /></Suspense>,
          },
          {
            path: 'ideas',
            element: <Suspense fallback={<PageFallback label="Loading ideas" />}><IdeasPage /></Suspense>,
          },
          {
            path: 'ideas/:id',
            element: <Suspense fallback={<PageFallback label="Loading idea" />}><IdeaDetailPage /></Suspense>,
          },
          {
            path: 'challenger/:id?', // one route, so the board stays mounted under the drawer of a card (#1281)
            element: <Suspense fallback={<PageFallback label="Loading challenger" />}><ChallengerPage /></Suspense>,
          },
          {
            path: 'challenger/budget',
            element: <Suspense fallback={<PageFallback label="Loading budget" />}><ChallengerBudgetPage /></Suspense>,
          },
          {
            path: 'challenger/rulings',
            element: <Suspense fallback={<PageFallback label="Loading rulings" />}><RulingsPage /></Suspense>,
          },
          {
            path: 'lab/:id?', // one route, so the list stays mounted (scroll, "Show more", focus) while the reading pane changes (#1418)
            element: <Suspense fallback={<PageFallback label="Loading the Lab" />}><LabPage /></Suspense>,
          },
          {
            path: 'manager',
            element: <Suspense fallback={<PageFallback label="Loading manager log" />}><ManagerPage /></Suspense>,
          },
          {
            path: 'logs',
            element: <Suspense fallback={<PageFallback label="Loading logs" />}><LogsPage /></Suspense>,
          },
          { path: 'dailies', element: <Suspense fallback={<PageFallback label="Loading dailies" />}><DailyPage /></Suspense> },
          { path: 'dailies/:id', element: <Suspense fallback={<PageFallback label="Loading daily" />}><DailyPage /></Suspense> },
          {
            path: 'daily',
            element: <Suspense fallback={<PageFallback label="Loading daily" />}><DailyStartPage /></Suspense>,
          },
          {
            path: 'daily/:id',
            element: <Suspense fallback={<PageFallback label="Loading daily" />}><DailyLivePage /></Suspense>,
          },
          {
            path: 'deploy',
            element: <Suspense fallback={<PageFallback label="Loading deploy" />}><DeployPage /></Suspense>,
          },
          {
            path: 'deploy/:sha',
            element: <Suspense fallback={<PageFallback label="Loading deployment" />}><DeploymentPage /></Suspense>,
          },
          {
            path: 'settings',
            element: <Suspense fallback={<PageFallback label="Loading settings" />}><RepoSettingsPage /></Suspense>,
          },
          { path: '*', element: <NotFound /> },
        ],
      },
      // pre-multi-repo URLs: same page in the last-used repo
      { path: '/factories', element: <LegacyRedirect to={() => '/workflows'} /> },
      { path: '/workflows', element: <LegacyRedirect to={() => '/workflows'} /> },
      { path: '/f/:name', element: <LegacyRedirect to={(p) => `/workflows/${encodeURIComponent(legacyWorkflowId(p.name ?? ''))}`} /> },
      { path: '/runs/:ticket/:seq', element: <LegacyRedirect to={(p) => `/runs/${p.ticket}/${p.seq}`} /> },
      { path: '*', element: <NotFound /> },
    ],
  },
])

export default function App() {
  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <TooltipProvider delay={300}>
          <RouterProvider router={router} />
          <Toaster position="bottom-right" />
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>
  )
}
