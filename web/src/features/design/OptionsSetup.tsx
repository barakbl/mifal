// Before building: how many options (1 to 3, default 2), a distinct direction for each (proposed by a short job, editable),
// the budget they will hold back, and "Build N options". Also used, in a dialog, to rebuild the options from the brief.
import { useState } from 'react'
import { HammerIcon, Loader2Icon, WandSparklesIcon } from 'lucide-react'
import { undoToast } from '@/lib/undo-toast'
import { ConfirmSheet } from '@/components/confirm-sheet'
import { Button } from '@/components/ui/button'
import { DisabledReason } from '@/components/hint'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import type { DirectionDraft, StudioState } from '@/lib/api/types'
import { formatCost } from '@/lib/format-run'
import { cn } from '@/lib/utils'
import { useRepoId } from '@/lib/repo'
import { useBrief, useDesignProfile, useOptionsPlan, useProposeDirections, useRefreshDesignProfile, useStartOptions } from './hooks'
import { ProposingDirections } from './ProposingDirections'
import { nextRadioIndex } from './roving'
import { pickedCount } from './questions'
import { activeOptions, canAfford, DEFAULT_OPTIONS, DIRECTIONS_CAP_USD, directionsValid, estimate, MAX_OPTIONS, MIN_BUILD_CAP_USD } from './options'

const blank = (): DirectionDraft => ({ name: '', direction: '' })

/** #1303: the demos take their colors and fonts from the repo's design profile. Without one (or with an old one) say so
 * before the options are built, with a button that makes it. */
function ProfileNotice() {
  const repo = useRepoId()
  const profile = useDesignProfile(repo)
  const make = useRefreshDesignProfile(repo)
  const p = profile.data
  if (!p) return null
  const none = !p.exists
  if (!none && !p.stale) return null
  const busy = p.running || make.isPending
  return (
    <div data-testid="profile-notice" role="note" className="flex flex-wrap items-center gap-3 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
      <p className="min-w-0 flex-1">
        {none
          ? "This repo has no design profile, so the demos get neutral colors and fonts (blue buttons), not your app's. The tickets will say so."
          : "The design profile is older than the app's styling: the demos may not look like the app."}
      </p>
      <Button variant="outline" size="sm" className="max-md:h-11" data-testid="make-profile" disabled={busy} onClick={() => make.mutate()}>
        {busy ? <Loader2Icon className="animate-spin" /> : <WandSparklesIcon />} {none ? 'Make a design profile' : 'Refresh the design profile'}
      </Button>
    </div>
  )
}

export function OptionsSetup({ number, state, rebuild = false, onStarted }: {
  number: number; state: StudioState; rebuild?: boolean; onStarted?: () => void
}) {
  const parked = state.status === 'waiting'
  const brief = useBrief(number, parked)
  const [count, setCount] = useState(() => (rebuild ? null : pickedCount(number)) ?? DEFAULT_OPTIONS) // Start's pick
  const [replacing, setReplacing] = useState(false)
  const [proposedAt, setProposedAt] = useState(0)
  const [drafts, setDrafts] = useState<DirectionDraft[]>(() => Array.from({ length: MAX_OPTIONS }, blank))
  // a rebuild starts from the directions of the active round, not from a blank form (seeded once, when the plan has loaded)
  const plan = useOptionsPlan(number, rebuild)
  const [seeded, setSeeded] = useState(false)
  const current = rebuild ? activeOptions(plan.data) : []
  if (rebuild && !seeded && current.length > 0) {
    setSeeded(true)
    setCount(Math.min(MAX_OPTIONS, current.length))
    setDrafts(Array.from({ length: MAX_OPTIONS }, (_, i) => (current[i] ? { name: current[i].name, direction: current[i].direction } : blank())))
  }
  const propose = useProposeDirections(number)
  const start = useStartOptions(number, rebuild)

  const b = brief.data
  const used = drafts.slice(0, count)
  const remaining = state.remaining_usd
  const { each, total } = estimate(remaining, count)
  const affordable = canAfford(remaining, count)
  const canBuild = parked && !!b?.approved && b.has_ui && !state.paused
  const valid = directionsValid(used)
  const edit = (i: number, patch: Partial<DirectionDraft>) => setDrafts((d) => d.map((x, k) => (k === i ? { ...x, ...patch } : x)))
  const typed = used.filter((d) => d.name.trim() || d.direction.trim()).length
  const doPropose = () => {
    setReplacing(false)
    setProposedAt(Date.now())
    // What was there when the person asked; Undo puts it back (also covers text typed while the job ran).
    const before = drafts
    propose.mutate(count, {
      onSuccess: (p) => {
        const hadText = before.slice(0, count).some((d) => d.name.trim() || d.direction.trim())
        setDrafts((d) => d.map((x, i) => p.options[i] ?? x))
        if (hadText) undoToast('Directions replaced', () => setDrafts(before))
      },
    })
  }
  const askPropose = () => (typed > 0 ? setReplacing(true) : doPropose())
  const doStart = () => start.mutate(used.map((d) => ({ name: d.name.trim(), direction: d.direction.trim() })), { onSuccess: () => onStarted?.() })

  if (!parked) return <Note>This design is closed.</Note>
  if (b && !b.has_ui) return <Note>The brief says this feature has no UI, so there is nothing to build.</Note>
  if (b && !b.approved) return <Note>Approve the brief to build demos from it.</Note>

  return (
    <div data-testid="options-setup" className="space-y-4 rounded-xl border bg-card p-4">
      <div className="space-y-1">
        <h2 className="text-sm font-semibold">{rebuild ? 'Rebuild options from the brief' : 'Build options'}</h2>
        <p className="text-sm text-muted-foreground">
          {rebuild
            ? 'A fresh round of options from the current brief. Earlier options and versions stay in history.'
            : 'Each option is built in parallel, with its own direction, so you can compare real alternatives.'}
        </p>
      </div>

      {!rebuild && <ProfileNotice />}

      <div className="flex flex-wrap items-center gap-3">
        <span id="options-count-label" className="text-sm font-medium">How many options?</span>
        <div
          role="radiogroup" aria-labelledby="options-count-label" className="flex gap-1.5"
          onKeyDown={(e) => {
            const radios = Array.from(e.currentTarget.querySelectorAll<HTMLElement>('[role="radio"]'))
            const to = nextRadioIndex(e.key, radios.indexOf(e.target as HTMLElement), radios.length)
            if (to === null || radios.indexOf(e.target as HTMLElement) < 0) return
            e.preventDefault()
            radios[to].focus()
            setCount(to + 1)
          }}
        >
          {Array.from({ length: MAX_OPTIONS }, (_, i) => i + 1).map((n) => (
            <Button
              key={n} role="radio" aria-checked={count === n} tabIndex={count === n ? 0 : -1} variant={count === n ? 'secondary' : 'outline'} size="sm"
              className="max-md:size-11" data-testid={`count-${n}`} onClick={() => setCount(n)}
            >
              {n}
            </Button>
          ))}
        </div>
        <DisabledReason
          reason={state.paused ? 'The run budget is used up. Raise it to propose directions.'
            : remaining < DIRECTIONS_CAP_USD ? `${formatCost(remaining)} left is below the ${formatCost(DIRECTIONS_CAP_USD)} cap for proposing directions. Raise the budget.` : null}
        >
          <Button
            variant="outline" size="sm" className="max-md:h-11" data-testid="propose-directions"
            disabled={propose.isPending || state.paused || remaining < DIRECTIONS_CAP_USD} onClick={askPropose}
          >
            {propose.isPending ? <Loader2Icon className="animate-spin" /> : <WandSparklesIcon />} Propose directions
            <span className="text-xs text-muted-foreground">up to {formatCost(DIRECTIONS_CAP_USD)}</span>
          </Button>
        </DisabledReason>
      </div>

      <ConfirmSheet
        open={replacing}
        testId="propose-replace-confirm"
        title={`Replace your ${typed} ${typed === 1 ? 'direction' : 'directions'}?`}
        description="Propose directions writes new names and directions over what you typed. You can undo it afterwards."
        confirmLabel="Replace"
        confirmTestId="propose-replace-yes"
        cancelLabel="Keep mine"
        cancelTestId="propose-replace-cancel"
        onConfirm={doPropose}
        onCancel={() => setReplacing(false)}
      />

      {propose.isPending && <ProposingDirections count={count} since={proposedAt} />}
      <ol hidden={propose.isPending} className={cn('grid gap-3', count === 2 && 'md:grid-cols-2', count === 3 && 'lg:grid-cols-3')}>
        {used.map((d, i) => {
          const n = `Option ${i + 1}`
          return (
            <li key={i} data-testid={`direction-${i}`} className="space-y-2 rounded-lg border p-3">
              <p className="text-xs font-medium text-muted-foreground">{n}</p>
              <Input
                aria-label={`${n} name`} value={d.name} maxLength={60} placeholder="Name, e.g. Dense table"
                className="max-md:h-11" onChange={(e) => edit(i, { name: e.target.value })}
              />
              <Textarea
                aria-label={`${n} direction`} value={d.direction} maxLength={600} rows={3}
                placeholder="What is different: layout, interaction model…" onChange={(e) => edit(i, { direction: e.target.value })}
              />
            </li>
          )
        })}
      </ol>

      <div className="flex flex-wrap items-center gap-3">
        <p data-testid="options-budget" className={cn('min-w-0 flex-1 text-xs', affordable ? 'text-muted-foreground' : 'text-status-fail-text')} role={affordable ? undefined : 'alert'}>
          {state.paused ? 'The run budget is used up. Raise it to build.'
            : !affordable ? `${formatCost(remaining)} left is too little for ${count} options (each needs at least ${formatCost(MIN_BUILD_CAP_USD)}). Raise the budget or build fewer.`
            : `Up to ${formatCost(each)} each, ${formatCost(total)} held back of ${formatCost(remaining)} left.`}
        </p>
        <Button
          className="max-md:h-11" data-testid="build-options" disabled={!canBuild || !valid || !affordable || start.isPending} onClick={doStart}
        >
          {start.isPending ? <Loader2Icon className="animate-spin" /> : <HammerIcon />} {rebuild ? 'Rebuild' : 'Build'} {count} {count === 1 ? 'option' : 'options'}
        </Button>
      </div>
      {!valid && <p className="text-xs text-muted-foreground" data-testid="options-invalid">
        {count > 1 ? 'Each option needs its own name and a direction that differs from the others.' : 'Give the option a name.'}
      </p>}
    </div>
  )
}

function Note({ children }: { children: React.ReactNode }) {
  return <p data-testid="design-canvas-empty" className="rounded-xl border border-dashed bg-muted/30 p-6 text-center text-sm text-muted-foreground">{children}</p>
}
