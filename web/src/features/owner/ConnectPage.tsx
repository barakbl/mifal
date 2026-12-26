// The page the one-time link opens (`/connect#<code>`). The code leaves the address bar before anything else happens,
// so it never stays in the history, then it connects this browser and goes to the board.
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api/client'
import { markConnected } from '@/lib/owner-connect'

// The code works once: React's double effect in development must not send it twice.
const used = new Map<string, Promise<unknown>>()

export default function ConnectPage() {
  const navigate = useNavigate()
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    const code = window.location.hash.replace(/^#/, '')
    if (code) window.history.replaceState(null, '', window.location.pathname)
    const key = code || '(none)'
    if (!used.has(key)) used.set(key, code ? api.connectOwner(code) : Promise.reject(new Error('This link has no code. Run mifal open to make one.')))
    used.get(key)!.then(
      () => { markConnected(); void navigate('/', { replace: true }) },
      (e: Error) => setError(e.message),
    )
  }, [navigate])
  return (
    <main className="mx-auto grid min-h-dvh max-w-md content-center gap-3 px-4 py-10" data-testid="connect-page">
      {error ? (
        <>
          <h1 className="text-lg font-semibold">Could not connect</h1>
          <p role="alert" className="break-words text-sm text-muted-foreground" data-testid="connect-page-error">{error}</p>
          <Button className="max-md:min-h-11" onClick={() => void navigate('/', { replace: true })}>Go to mifal</Button>
        </>
      ) : (
        <p role="status" className="text-sm text-muted-foreground">Connecting this browser…</p>
      )}
    </main>
  )
}
