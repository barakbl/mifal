import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

/** The Lab's error box: a red outline, what failed, what to check, the server's own words in small mono, and Try again (R71). */
export function ErrorBox({ title, message, onRetry, retrying, className, hint }: { title: string; message: string; hint?: string; onRetry?: () => void; retrying?: boolean; className?: string }) {
  return (
    <div role="alert" data-testid="lab-error" className={cn('grid justify-items-start gap-2 rounded-lg border border-destructive p-4', className)}>
      <p className="font-semibold">{title}</p>
      <p>{hint ?? 'Check that mifal is running, then try again.'}</p>
      {message ? <p className="font-mono text-xs break-words text-muted-foreground [overflow-wrap:anywhere]">{message}</p> : null}
      {onRetry ? <Button type="button" variant="outline" onClick={onRetry} disabled={retrying} className="mt-1 h-9 max-md:h-11 pointer-coarse:h-11" data-action="retry">Try again</Button> : null}
    </div>
  )
}
