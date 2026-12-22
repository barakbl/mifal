import { LoaderCircleIcon, RotateCwIcon, SendIcon } from 'lucide-react'
import { useId, useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { effortName } from '@/features/modelpicker/lib'
import { api, HttpError, qk } from '@/lib/api/client'
import type { AttentionItem, Effort, ModelFamily } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { causeLabel, EFFORTS, estimateLine, optionCostLine, sendBackOption } from './lib'

/** What "Send" posts: the `coder` choice of the "not done" review with the note, model and effort. */
export interface SendBackBody { answers: ['coder']; note: string; model: ModelFamily; effort: Effort }

export interface ReviewCardProps {
  item: AttentionItem
  /** an option or Send is running: every button waits */
  pending?: boolean
  pendingOption?: number | null
  onOption: (index: number) => void
  onSend: (body: SendBackBody) => Promise<void>
  /** the buttons below the card (Write my own, Dismiss, Discuss) */
  children?: ReactNode
  /** the test id of the analysis paragraph (the inbox rows keep `inbox-summary`) */
  summaryTestId?: string
}

const LONG_TEXT = 220

/** 1: what happened. At most 3 lines; "More" opens the rest. */
export function WhatHappened({ text, testId = 'review-card-summary' }: { text: string; testId?: string }) {
  const [more, setMore] = useState(false)
  const id = useId()
  const long = text.length > LONG_TEXT || text.split('\n').length > 3
  return (
    <div className="min-w-0">
      <p id={id} data-testid={testId} className={cn('text-sm break-words whitespace-pre-line text-foreground/90', !more && 'line-clamp-3')}>{text}</p>
      {long && (
        <button type="button" data-testid="review-card-more" aria-expanded={more} aria-controls={id} onClick={() => setMore(!more)} className="mt-0.5 inline-flex min-h-11 items-center rounded text-xs font-medium text-brand underline-offset-2 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-6">
          {more ? 'Less' : 'More'}
        </button>
      )}
    </div>
  )
}

/** 2: why it's stuck. */
export function CauseChip({ cause }: { cause: string | null | undefined }) {
  const label = causeLabel(cause)
  if (!label) return null
  return (
    <p data-testid="review-card-cause" className="w-fit max-w-full rounded-full border border-status-warn/40 bg-status-warn/10 px-2.5 py-0.5 text-xs font-medium break-words text-status-warn-text">
      <span className="sr-only">Why it is stuck: </span>{label}
    </p>
  )
}

/** 4: the usual choice, as a quiet line under the options. */
export function UsualChoiceHint({ text }: { text: string | null | undefined }) {
  if (!text) return null
  return <p data-testid="review-card-usual" className="text-xs text-muted-foreground">{text}</p>
}

/** An option's `why` as one line; a tap on it opens the rest (no native tooltip: it would hide text from touch). */
function WhyLine({ why, recommended }: { why: string; recommended: boolean }) {
  const [open, setOpen] = useState(false)
  return (
    <button
      type="button" data-testid="manager-why" aria-expanded={open} onClick={() => setOpen(!open)}
      className={cn('min-w-0 rounded text-left text-xs text-muted-foreground outline-none focus-visible:ring-3 focus-visible:ring-ring/50', open ? 'break-words' : 'truncate')}
    >
      {recommended && <span className="font-medium text-brand">Recommended. </span>}{why}
    </button>
  )
}

function Options({ item, pending, pendingOption, onOption, expander, loadingIndex }: Pick<ReviewCardProps, 'item' | 'pending' | 'pendingOption' | 'onOption'> & { expander?: { index: number; open: boolean }; loadingIndex?: number }) {
  const label = (text: string) => (item.issue_number != null ? `${text} for #${item.issue_number}` : `${text}: ${item.title}`)
  return (
    <div data-testid="manager-options" className="flex flex-col gap-2">
      {(item.options ?? []).map((o) => {
        const cost = optionCostLine(o, item)
        return (
          <div key={o.index} className="flex min-w-0 flex-col gap-1 sm:flex-row sm:items-center sm:gap-3">
            <Button
              type="button" variant={o.recommended ? 'default' : 'outline'} data-testid="manager-option" data-recommended={o.recommended ? 'true' : undefined}
              className="min-h-11 w-full sm:w-auto sm:min-h-8 sm:shrink-0" disabled={pending || loadingIndex === o.index} aria-label={label(o.label)} aria-busy={pendingOption === o.index || undefined}
              aria-expanded={expander?.index === o.index ? expander.open : undefined}
              onClick={() => onOption(o.index)}
            >
              {pendingOption === o.index && <LoaderCircleIcon aria-hidden className="animate-spin" />}
              {o.label}
              {loadingIndex === o.index && <span data-testid="manager-option-loading" className="inline-flex items-center gap-1 text-xs font-normal"><LoaderCircleIcon aria-hidden className="animate-spin" />Loading the Coder model…</span>}
            </Button>
            <div className="flex min-w-0 flex-col gap-0.5 text-xs text-muted-foreground">
              {o.unable && <span data-testid="manager-unable" className="w-fit rounded border border-status-fail/40 px-1.5 py-0.5 font-medium text-status-fail-text">Unable</span>}
              {o.why && (
                <WhyLine why={o.why} recommended={!!o.recommended} />
              )}
              {cost && <span data-testid={o.recommended && item.forecast === cost ? 'manager-forecast' : 'manager-cost'} className="min-w-0 break-words">{cost}</span>}
            </div>
          </div>
        )
      })}
    </div>
  )
}

const asFamily = (m: string | null | undefined): ModelFamily => ((m ?? '').toLowerCase().includes('opus') ? 'opus' : 'sonnet')
const asEffort = (e: string | null | undefined): Effort => ((EFFORTS as readonly string[]).includes(e ?? '') ? (e as Effort) : 'high')

/** 5: Send back to the Coder: the note, the model toggle, the effort, the price, Send. */
function SendBackToCoder({ item, noteStart, onSend, disabled }: { item: AttentionItem; noteStart: string; onSend: ReviewCardProps['onSend']; disabled?: boolean }) {
  const repo = item.repo
  const n = item.issue_number as number
  const preset = useQuery({ queryKey: qk.coderPreset(repo, n), queryFn: () => api.getCoderModelPreset(repo, n), retry: false, retryOnMount: false })
  const [edit, setEdit] = useState<{ model?: ModelFamily; effort?: Effort }>({})
  const [noteEdit, setNoteEdit] = useState<string | null>(null)
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const id = useId()
  const data = preset.data
  const model = edit.model ?? asFamily(data?.preset.model)
  const effort = edit.effort ?? asEffort(data?.preset.effort)
  const changed = !!data && (model !== asFamily(data.preset.model) || effort !== asEffort(data.preset.effort))
  const est = useQuery({
    queryKey: ['repo', repo, 'issue', n, 'model-estimate', model, effort] as const,
    queryFn: () => api.getModelEstimate(repo, n, model, effort),
    enabled: changed,
    staleTime: 0,
  })
  if (preset.isPending) return <Skeleton data-testid="review-card-send-loading" aria-label="Loading the Coder model" className="h-24 w-full" />
  if (preset.isError || !data) {
    return (
      <div role="alert" data-testid="review-card-send-error" className="flex flex-col items-start gap-2 rounded-lg bg-status-fail/8 p-3 text-sm ring-1 ring-status-fail/25 ring-inset">
        <p>Couldn’t load the Coder model. <span className="text-muted-foreground">{preset.error instanceof Error ? preset.error.message : ''}</span></p>
        <Button size="sm" variant="outline" className="min-h-11 sm:min-h-8" onClick={() => void preset.refetch()} disabled={preset.isFetching}><RotateCwIcon className={cn(preset.isFetching && 'animate-spin')} /> Retry</Button>
      </div>
    )
  }
  const estimate = changed ? est.data : data.estimate
  const line = estimate ? estimateLine(estimate, model, effort) : null
  const note = noteEdit ?? noteStart
  const send = async () => {
    setSending(true)
    setError(null)
    try {
      await onSend({ answers: ['coder'], note: note.trim(), model, effort })
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : 'The server refused.')
    } finally {
      setSending(false)
    }
  }
  return (
    <section aria-label="Send back to the Coder" data-testid="review-card-send" className="flex min-w-0 flex-col gap-3 rounded-lg border bg-muted/30 p-3">
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`${id}-note`} className="text-sm font-medium">Note for the Coder</label>
        <Textarea id={`${id}-note`} data-testid="review-card-note" value={note} onChange={(e) => setNoteEdit(e.target.value)} className="max-h-48 min-h-20 bg-background md:text-sm" />
      </div>
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
        <fieldset className="min-w-0">
          <legend className="mb-1 text-xs font-medium text-muted-foreground">Coder model</legend>
          <div className="grid grid-cols-2 gap-1.5" data-testid="review-card-model">
            {(['sonnet', 'opus'] as const).map((m) => (
              <label key={m} className={cn('flex min-h-11 cursor-pointer items-center justify-center rounded-lg border bg-background px-4 text-sm font-medium has-[:focus-visible]:ring-3 has-[:focus-visible]:ring-ring/50 sm:min-h-8', model === m && 'border-brand/60 bg-brand/10 text-brand')}>
                <input type="radio" name={`${id}-model`} value={m} checked={model === m} onChange={() => setEdit({ ...edit, model: m })} className="sr-only" data-testid={`review-card-model-${m}`} />
                {m === 'sonnet' ? 'Sonnet' : 'Opus'}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="flex min-w-0 flex-col gap-1">
          <label htmlFor={`${id}-effort`} className="text-xs font-medium text-muted-foreground">Effort</label>
          <select id={`${id}-effort`} data-testid="review-card-effort" value={effort} onChange={(e) => setEdit({ ...edit, effort: e.target.value as Effort })} className="min-h-11 w-full rounded-lg border bg-background px-2 text-sm sm:min-h-8 sm:w-auto">
            {EFFORTS.map((e) => <option key={e} value={e}>{effortName(e)}</option>)}
          </select>
        </div>
      </div>
      {data.why && <p data-testid="review-card-why" className="text-xs text-muted-foreground">{data.why}</p>}
      <p data-testid="review-card-estimate" aria-live="polite" className="text-xs break-words text-muted-foreground">
        {changed && est.isFetching ? 'Updating the estimate…' : changed && est.isError ? 'Could not estimate this setting.' : line ?? 'No Coder cost history in this repo yet, so there is no estimate.'}
      </p>
      <div role="status" aria-live="polite" className="empty:hidden">
        {error && <p role="alert" data-testid="review-card-send-failed" className="text-sm text-status-fail-text">{error}</p>}
      </div>
      <Button type="button" data-testid="review-card-send-button" className="min-h-11 w-full sm:min-h-8 sm:w-auto sm:self-start" disabled={disabled || sending} aria-busy={sending || undefined} onClick={() => void send()}>
        {sending ? <LoaderCircleIcon aria-hidden className="animate-spin" /> : <SendIcon aria-hidden />}
        {sending ? 'Sending…' : 'Send'}
      </Button>
    </section>
  )
}

/**
 * The review card (#1067): what happened, why it is stuck, the options with cost, the usual choice and "Send back to the
 * Coder". The inbox's `manager` item and the run page's review show this one.
 */
export function ReviewCard({ item, pending, pendingOption, onOption, onSend, children, summaryTestId }: ReviewCardProps) {
  const send = sendBackOption(item)
  const sendable = !!send && item.issue_number != null
  // the preset says whether a "not done" review waits: without it (409, no network) the option applies as before
  const probe = useQuery({ queryKey: qk.coderPreset(item.repo, item.issue_number ?? 0), queryFn: () => api.getCoderModelPreset(item.repo, item.issue_number as number), retry: false, retryOnMount: false, enabled: sendable })
  const notWaiting = probe.error instanceof HttpError && probe.error.status === 409
  const [open, setOpen] = useState(false)
  // while the preset loads the option waits; after any failure but a 409 the panel opens with its error and Retry
  const loading = sendable && probe.isPending
  const expands = sendable && !notWaiting && !loading
  const onPick = (index: number) => {
    if (loading && send && index === send.index) return
    if (expands && send && index === send.index) setOpen((o) => !o)
    else onOption(index)
  }
  return (
    <div data-testid="review-card" className="flex min-w-0 flex-col gap-3">
      <WhatHappened text={item.summary} testId={summaryTestId} />
      <CauseChip cause={item.cause} />
      <Options item={item} pending={pending} pendingOption={pendingOption} onOption={onPick} expander={expands && send ? { index: send.index, open } : undefined} loadingIndex={loading && send ? send.index : undefined} />
      <UsualChoiceHint text={item.usual_choice} />
      {expands && open && <SendBackToCoder item={item} noteStart={send?.note ?? ''} onSend={onSend} disabled={pending} />}
      {children && <div className="flex flex-col gap-2">{children}</div>}
    </div>
  )
}
