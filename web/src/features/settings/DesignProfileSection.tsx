import { Hint } from '@/components/hint'
import { useRef, useState } from 'react'
import { toast } from 'sonner'
import { CircleCheckIcon, ImagePlusIcon, InfoIcon, LoaderCircleIcon, RefreshCwIcon, TriangleAlertIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import {
  useDeleteProfileScreenshot, useDesignProfile, useRefreshDesignProfile, useUploadProfileScreenshot,
} from '@/features/design/hooks'
import { api } from '@/lib/api/client'
import type { DesignProfileState } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { SectionCard } from './layout'

const MAX_SHOTS = 8
const ACCEPT = 'image/png,image/jpeg,image/webp'

function when(iso: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
}

function StatusBadge({ state }: { state: DesignProfileState }) {
  const text = state.running ? 'Making…' : state.status === 'ok' ? 'Made from the app' : state.status === 'neutral' ? 'Neutral' : 'Not made yet'
  const tone = state.running || state.status === 'missing'
    ? 'bg-muted text-muted-foreground ring-border'
    : state.status === 'neutral'
      ? 'bg-status-warn/10 text-status-warn-text ring-status-warn/25'
      : 'bg-status-ok/10 text-status-ok-text ring-status-ok/25'
  return (
    <span data-testid="design-profile-status" role="status" className={cn('inline-flex h-5 items-center gap-1 rounded-full px-2 text-[11px] font-medium ring-1 ring-inset', tone)}>
      {state.running ? <LoaderCircleIcon className="size-3 animate-spin" aria-hidden /> : state.status === 'ok' ? <CircleCheckIcon className="size-3" aria-hidden /> : null}
      {text}
    </span>
  )
}

function Screenshots({ repo, state }: { repo: string; state: DesignProfileState }) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const upload = useUploadProfileScreenshot(repo)
  const remove = useDeleteProfileScreenshot(repo)
  const full = state.screenshots.length >= MAX_SHOTS
  const [busy, setBusy] = useState(false)
  // one at a time, one toast at the end: "3 of 5 added" instead of a toast per failed file
  const send = async (files: FileList | File[]) => {
    const room = MAX_SHOTS - state.screenshots.length
    const list = Array.from(files).slice(0, room)
    if (list.length === 0 || busy) return
    setBusy(true)
    let added = 0
    let firstError = ''
    for (const f of list) {
      try {
        await upload.mutateAsync(f)
        added += 1
      } catch (e) {
        if (!firstError) firstError = e instanceof Error ? e.message : 'Could not upload the screenshot'
      }
    }
    setBusy(false)
    if (added === list.length) { if (list.length > 1) toast.success(`${added} of ${list.length} added`) }
    else if (list.length === 1) toast.error(firstError)
    else toast.error(`${added} of ${list.length} added`, { description: firstError })
  }
  return (
    <div className="space-y-3 px-4 py-4 sm:px-5" data-testid="design-profile-shots">
      <div>
        <p className="text-sm font-medium">Screenshots of the real app</p>
        <p className="text-xs text-muted-foreground">The profile and the demo builder look at them. PNG, JPEG or WebP, up to 5 MB each, at most {MAX_SHOTS}.</p>
      </div>
      {state.screenshots.length > 0 && (
        <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {state.screenshots.map((s) => (
            <li key={s.id} className="relative overflow-hidden rounded-lg border bg-muted" data-testid="design-profile-shot">
              <img src={api.profileScreenshotUrl(repo, s.id)} alt={s.name || 'Screenshot of the app'} loading="lazy" className="aspect-video w-full object-cover object-top" />
              <p className="truncate px-2 py-1 text-[11px] text-muted-foreground"><Hint text={s.name}>{s.name}</Hint></p>
              <button
                type="button"
                aria-label={`Remove screenshot ${s.name}`}
                disabled={remove.isPending}
                onClick={() => remove.mutate(s.id)}
                className="absolute top-1.5 right-1.5 grid size-8 place-items-center rounded-full bg-background/90 text-foreground shadow ring-1 ring-border hover:bg-background focus-visible:ring-2 focus-visible:ring-ring max-md:size-11"
              >
                <XIcon className="size-4" aria-hidden />
              </button>
            </li>
          ))}
        </ul>
      )}
      <div
        onDragOver={(e) => { e.preventDefault(); if (!full) setOver(true) }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); if (!full) void send(e.dataTransfer.files) }}
        className={cn('flex flex-wrap items-center gap-3 rounded-lg border border-dashed px-4 py-3', over && 'border-ring bg-accent/40')}
      >
        <input
          ref={input} type="file" accept={ACCEPT} multiple hidden data-testid="design-profile-file"
          onChange={(e) => { if (e.target.files) void send(e.target.files); e.target.value = '' }}
        />
        <Button type="button" variant="outline" className="max-md:h-11" disabled={full || busy} onClick={() => input.current?.click()}>
          {busy ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : <ImagePlusIcon aria-hidden />}
          Add screenshots
        </Button>
        <span className="text-xs text-muted-foreground">{full ? `That is the most (${MAX_SHOTS}): remove one to add another.` : 'or drop images here'}</span>
      </div>
    </div>
  )
}

/** Repo settings: the design profile the demos are built from (docs/design-studio.md). */
export function DesignProfileSection({ repo }: { repo: string }) {
  const profile = useDesignProfile(repo)
  const refresh = useRefreshDesignProfile(repo)
  const state = profile.data
  const busy = refresh.isPending || !!state?.running
  const styling = state?.changed_files.filter((f) => f !== 'screenshots') ?? []
  return (
    <SectionCard
      id="design"
      title="Design"
      description="How this app looks, so the demos of new features look like it."
      action={state && <StatusBadge state={state} />}
    >
      {profile.isPending ? (
        <div data-testid="design-profile-loading" className="space-y-2 px-4 py-4 sm:px-5"><Skeleton className="h-4 w-1/3" /><Skeleton className="h-16 w-full" /></div>
      ) : profile.isError || !state ? (
        <div data-testid="design-profile-error" className="flex flex-wrap items-center gap-3 px-4 py-4 text-sm sm:px-5">
          <TriangleAlertIcon className="size-4 shrink-0 text-status-warn-text" aria-hidden />
          <span className="min-w-0 flex-1 break-words">{profile.error instanceof Error ? profile.error.message : 'Could not load the design profile.'}</span>
          <Button type="button" variant="outline" className="max-md:h-11" onClick={() => void profile.refetch()}>Try again</Button>
        </div>
      ) : (
        <>
          {state.stale && state.exists && (
            <div role="status" data-testid="design-profile-stale" className="flex flex-wrap items-center gap-3 bg-status-warn/10 px-4 py-3 text-sm sm:px-5">
              <TriangleAlertIcon className="size-4 shrink-0 text-status-warn-text" aria-hidden />
              <span className="min-w-0 flex-1 break-words">
                {styling.length > 0 ? 'The styling changed since this profile was made' : 'The screenshots changed since this profile was made'}
                {styling.length > 0 && <span className="text-muted-foreground"> ({styling.slice(0, 3).join(', ')})</span>}.
              </span>
              <Button type="button" size="sm" className="max-md:h-11" disabled={busy} onClick={() => refresh.mutate()}>Refresh now</Button>
            </div>
          )}
          <div className="space-y-3 px-4 py-4 sm:px-5" data-testid="design-profile-body">
            {state.status === 'neutral' || (!state.exists && !state.recognisable) ? (
              <p data-testid="design-profile-note" className="flex items-start gap-2 text-sm">
                <InfoIcon className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
                <span>No recognisable styling: demos use a neutral look. Add screenshots of the app and refresh to describe it.</span>
              </p>
            ) : !state.exists ? (
              <p className="text-sm text-muted-foreground" data-testid="design-profile-missing">
                No profile yet. Make one so demos use this app&apos;s tokens, fonts and light/dark colours. It is made once and kept with the repo&apos;s mifal files.
              </p>
            ) : null}
            {state.exists && state.summary && (
              <pre data-testid="design-profile-summary" className="max-h-48 overflow-auto rounded-lg bg-muted px-3 py-2 font-sans text-xs/5 break-words whitespace-pre-wrap">{state.summary}</pre>
            )}
            {state.exists && (
              <p className="text-xs text-muted-foreground">Made {when(state.made_at)}{state.css_bytes ? ` · ${(state.css_bytes / 1000).toFixed(1)} KB of CSS` : ''}{state.cost_usd > 0 ? ` · $${state.cost_usd.toFixed(2)}` : ''}</p>
            )}
            {state.error && (
              <p role="alert" data-testid="design-profile-failed" className="flex items-start gap-2 text-sm text-status-fail-text">
                <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden />
                <span className="min-w-0 break-words">The last refresh failed{state.exists ? ', the previous profile is kept' : ''}: {state.error}</span>
              </p>
            )}
            <Button type="button" variant={state.exists ? 'outline' : 'default'} className="max-md:h-11" disabled={busy} onClick={() => refresh.mutate()} data-testid="design-profile-refresh">
              {busy ? <LoaderCircleIcon className="animate-spin" aria-hidden /> : <RefreshCwIcon aria-hidden />}
              {busy ? 'Making the profile…' : state.exists ? 'Refresh profile' : 'Make the profile'}
            </Button>
          </div>
          <Screenshots repo={repo} state={state} />
        </>
      )}
    </SectionCard>
  )
}
