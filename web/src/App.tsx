import { lazy, Suspense } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createBrowserRouter, Outlet, RouterProvider } from 'react-router'
import { CommandPalette } from '@/app/CommandPalette'
import { GlobalCommands } from '@/app/GlobalCommands'
import NotFound from '@/app/NotFound'
import { ThemeProvider } from '@/app/theme'
import { Toaster } from '@/components/ui/sonner'
import { TooltipProvider } from '@/components/ui/tooltip'
import FactoriesPage from '@/features/factories/FactoriesPage'
import { NewFactoryDialog } from '@/features/factories/NewFactoryDialog'
import { HttpError } from '@/lib/api/client'

// The editor (React Flow, elkjs, …) is the bulk of the bundle: load it on demand.
const EditorPage = lazy(() => import('@/features/editor/EditorPage'))

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: false,
      retry: (count, err) => !(err instanceof HttpError && err.status < 500) && count < 1,
    },
  },
})

function RootLayout() {
  return (
    <>
      <Outlet />
      <GlobalCommands />
      <CommandPalette />
      <NewFactoryDialog />
    </>
  )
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
      { path: '/', element: <FactoriesPage /> },
      { path: '/f/:name', element: <EditorRoute /> },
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
