import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { LoaderCircleIcon, RotateCwIcon, TriangleAlertIcon } from 'lucide-react'
import { useBlocker } from 'react-router'
import { toast } from 'sonner'
import { SiteHeader } from '@/components/site-header'
import { TAB_BAR_PAD } from '@/components/mobile-tab-bar'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { useRuntime } from '@/hooks/use-runtime'
import { api, qk } from '@/lib/api/client'
import type { RuntimeSettings } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { controlCls, describedBy, NumberField, SettingRow, Stepper, useFieldIds } from './fields'
import { HealthSection } from './HealthSection'
import {
  BOUNDS, CUSTOM_MODEL, MODEL_PRESETS, isDirty, toForm, toSettings, validate, type SettingsForm,
} from './model'

const SECTIONS = [
  { id: 'repository', label: 'Repository' },
  { id: 'runtime', label: 'Runtime' },
  { id: 'limits', label: 'Limits' },
  { id: 'health', label: 'Health' },
] as const

function SectionCard({ id, title, description, children }: { id: string; title: string; description: string; children: React.ReactNode }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="scroll-mt-24">
      <div className="mb-3">
        <h2 id={`${id}-title`} className="text-base font-semibold tracking-tight">{title}</h2>
        <p className="mt-0.5 text-sm text-muted-foreground">{description}</p>
      </div>
      <div className="divide-y overflow-hidden rounded-xl border bg-card shadow-[var(--shadow-card)]">{children}</div>
    </section>
  )
}

function SectionNav({ active, onPick }: { active: string; onPick: (id: string) => void }) {
  return (
    <nav aria-label="Settings sections" className="max-md:-mx-4 max-md:overflow-x-auto max-md:px-4 max-md:pb-1 md:sticky md:top-24">
      <ul className="flex gap-1.5 md:flex-col md:gap-0.5">
        {SECTIONS.map((s) => (
          <li key={s.id} className="shrink-0">
            <button
              type="button"
              data-testid={`settings-nav-${s.id}`}
              aria-current={active === s.id ? 'true' : undefined}
              onClick={() => onPick(s.id)}
              className={cn(
                'inline-flex h-11 items-center rounded-full border px-4 text-sm font-medium outline-none transition-colors focus-visible:ring-3 focus-visible:ring-ring/50',
                'md:h-8 md:w-full md:rounded-md md:border-transparent md:px-3',
                active === s.id ? 'border-foreground/20 bg-muted text-foreground' : 'text-muted-foreground hover:bg-muted/60 hover:text-foreground',
              )}
            >
              {s.label}
            </button>
          </li>
        ))}
      </ul>
    </nav>
  )
}

function useScrollSpy(): [string, (id: string) => void] {
  const [active, setActive] = useState<string>(SECTIONS[0].id)
  useEffect(() => {
    if (typeof IntersectionObserver === 'undefined') return
    const io = new IntersectionObserver(
      (entries) => {
        const visible = entries.filter((e) => e.isIntersecting).sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top)
        if (visible[0]) setActive(visible[0].target.id)
      },
      { rootMargin: '-96px 0px -60% 0px' },
    )
    for (const s of SECTIONS) {
      const el = document.getElementById(s.id)
      if (el) io.observe(el)
    }
    return () => io.disconnect()
  }, [])
  const pick = (id: string) => {
    setActive(id)
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    document.getElementById(id)?.scrollIntoView({ behavior: reduce ? 'auto' : 'smooth', block: 'start' })
  }
  return [active, pick]
}

/* ------------------------------------------------------------------------------------------ */

function FormBody({ data, detectedRepo }: { data: RuntimeSettings; detectedRepo: string | null }) {
  const qc = useQueryClient()
  const [form, setForm] = useState<SettingsForm>(() => toForm(data))
  const [seen, setSeen] = useState(data)
  const [showErrors, setShowErrors] = useState(false)
  const [active, pick] = useScrollSpy()

  // adopt server changes while the form is clean
  if (seen !== data) {
    setSeen(data)
    if (!isDirty(form, toForm(seen))) setForm(toForm(data))
  }

  const base = toForm(data)
  const dirty = isDirty(form, base)
  const errors = validate(form)
  const errorCount = Object.keys(errors).length
  const set = <K extends keyof SettingsForm>(k: K, v: SettingsForm[K]) => setForm((f) => ({ ...f, [k]: v }))
  const err = (k: keyof SettingsForm) => (showErrors || form[k] !== base[k] ? errors[k] : undefined)

  const save = useMutation({
    mutationFn: (body: RuntimeSettings) => api.saveSettings(body),
    onSuccess: (res) => {
      qc.setQueryData(qk.settings, res)
      void qc.invalidateQueries({ queryKey: qk.runtime })
      void qc.invalidateQueries({ queryKey: qk.doctor })
      setSeen(res)
      setForm(toForm(res))
      setShowErrors(false)
      toast.success('Settings saved')
    },
    onError: (e: Error) => toast.error('Could not save settings', { description: e.message }),
  })

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault()
    if (!dirty || save.isPending) return
    if (errorCount > 0) {
      setShowErrors(true)
      return
    }
    save.mutate(toSettings(form, data))
  }

  // ---- unsaved-changes guard (same approach as the editor) ----
  const blocker = useBlocker(({ currentLocation, nextLocation }) => dirty && currentLocation.pathname !== nextLocation.pathname)
  useEffect(() => {
    if (!dirty) return
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = ''
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    return () => window.removeEventListener('beforeunload', onBeforeUnload)
  }, [dirty])

  const repoField = useFieldIds()
  const branchField = useFieldIds()
  const pollField = useFieldIds()
  const pollOverride = useRuntime().data?.poll_interval_override_s ?? null
  const concField = useFieldIds()
  const modelField = useFieldIds()
  const customField = useFieldIds()
  const atField = useFieldIds()
  const turnsField = useFieldIds()
  const ctField = useFieldIds()
  const costField = useFieldIds()
  const durField = useFieldIds()

  const modelItems = [...MODEL_PRESETS.map((m) => ({ value: m.value as string, label: m.label })), { value: CUSTOM_MODEL, label: 'Custom model id…' }]

  return (
    <form onSubmit={submit} noValidate className="contents">
      <div className="grid grid-cols-[minmax(0,1fr)] gap-6 md:grid-cols-[11rem_minmax(0,1fr)] md:gap-10">
        <SectionNav active={active} onPick={pick} />

        <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-10">
          <SectionCard id="repository" title="Repository" description="Which GitHub repository mifal watches, and where PRs are opened.">
            <SettingRow
              label="Repository"
              htmlFor={repoField.id}
              descId={repoField.descId}
              error={err('repo')}
              help={
                <>
                  {detectedRepo
                    ? <>Detected from the git remote: <span data-testid="detected-repo" className="font-mono text-foreground">{detectedRepo}</span>. </>
                    : <>No GitHub remote detected. </>}
                  Set this only to override it.
                </>
              }
            >
              <Input
                id={repoField.id}
                data-testid="settings-repo"
                value={form.repo}
                placeholder={detectedRepo ?? 'owner/name'}
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                aria-invalid={!!err('repo') || undefined}
                aria-describedby={describedBy(repoField.descId, true, !!err('repo'))}
                onChange={(e) => set('repo', e.target.value)}
                className={cn(controlCls, 'font-mono text-[13px]')}
              />
            </SettingRow>
            <SettingRow label="Base branch" htmlFor={branchField.id} descId={branchField.descId} error={err('base_branch')} help="Branch that PRs are opened against and worktrees start from. Empty uses the repository’s default branch.">
              <Input
                id={branchField.id}
                data-testid="settings-base-branch"
                value={form.base_branch}
                placeholder="default branch"
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                aria-invalid={!!err('base_branch') || undefined}
                aria-describedby={describedBy(branchField.descId, true, !!err('base_branch'))}
                onChange={(e) => set('base_branch', e.target.value)}
                className={cn(controlCls, 'font-mono text-[13px]')}
              />
            </SettingRow>
          </SectionCard>

          <SectionCard id="runtime" title="Runtime" description="How often mifal looks for work and how much it runs at once.">
            <SettingRow label="Poll interval" htmlFor={pollField.id} descId={pollField.descId} error={err('poll_interval_s')} help={`How often GitHub is checked for new and changed issues. At least ${BOUNDS.poll_interval_s.min} seconds.`}>
              <NumberField id={pollField.id} testId="settings-poll-interval" value={form.poll_interval_s} onChange={(v) => set('poll_interval_s', v)} unit="seconds" invalid={!!err('poll_interval_s')} describedby={describedBy(pollField.descId, true, !!err('poll_interval_s'))} />
              {pollOverride != null && (
                <p data-testid="poll-override-note" className="mt-1.5 text-xs text-muted-foreground">
                  Overridden: the server polls every {pollOverride}s because <code className="font-mono">MIFAL_POLL_INTERVAL_S</code> is set.
                </p>
              )}
            </SettingRow>
            <SettingRow label="Max concurrent runs" htmlFor={concField.id} descId={concField.descId} error={err('max_concurrent')} help={`Issues running at the same time (${BOUNDS.max_concurrent.min} to ${BOUNDS.max_concurrent.max}). Each run uses its own worktree and agent sessions.`}>
              <Stepper id={concField.id} testId="settings-max-concurrent" label="Max concurrent runs" value={form.max_concurrent} onChange={(v) => set('max_concurrent', v)} min={BOUNDS.max_concurrent.min} max={BOUNDS.max_concurrent.max} invalid={!!err('max_concurrent')} describedby={describedBy(concField.descId, true, !!err('max_concurrent'))} />
            </SettingRow>
            <SettingRow label="Default model" htmlFor={modelField.id} descId={modelField.descId} help="Used by agents that don’t set their own model, and by nodes without an override.">
              <Select value={form.model_choice} items={modelItems} onValueChange={(v) => set('model_choice', v as string)}>
                <SelectTrigger id={modelField.id} data-testid="settings-model" aria-describedby={describedBy(modelField.descId, true, false)} className="h-10 w-full md:h-9">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent alignItemWithTrigger={false}>
                  {modelItems.map((m) => (
                    <SelectItem key={m.value} value={m.value} className="min-h-11 md:min-h-0">
                      {m.label}
                      {m.value === MODEL_PRESETS[0].value && <span className="text-xs text-muted-foreground">(default)</span>}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {form.model_choice === CUSTOM_MODEL && (
                <div className="mt-2">
                  <label htmlFor={customField.id} className="sr-only">Custom model id</label>
                  <Input
                    id={customField.id}
                    data-testid="settings-custom-model"
                    value={form.custom_model}
                    placeholder="model id"
                    autoComplete="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    aria-invalid={!!err('custom_model') || undefined}
                    aria-describedby={err('custom_model') ? `${customField.descId}-err` : undefined}
                    onChange={(e) => set('custom_model', e.target.value)}
                    className={cn(controlCls, 'font-mono text-[13px]')}
                  />
                  <p id={`${customField.descId}-err`} role={err('custom_model') ? 'alert' : undefined} className={cn('text-xs text-destructive', err('custom_model') && 'mt-1.5')}>{err('custom_model')}</p>
                </div>
              )}
            </SettingRow>
          </SectionCard>

          <SectionCard id="limits" title="Limits" description="Guard rails that stop a run before it gets out of hand. Agents can override the first two in their frontmatter.">
            <SettingRow label="Agent step timeout" htmlFor={atField.id} descId={atField.descId} error={err('agent_timeout_min')} help="The longest a single agent step may take before it is stopped.">
              <NumberField id={atField.id} testId="settings-agent-timeout" inputMode="decimal" value={form.agent_timeout_min} onChange={(v) => set('agent_timeout_min', v)} unit="minutes" invalid={!!err('agent_timeout_min')} describedby={describedBy(atField.descId, true, !!err('agent_timeout_min'))} />
            </SettingRow>
            <SettingRow label="Agent max turns" htmlFor={turnsField.id} descId={turnsField.descId} error={err('agent_max_turns')} help="Conversation turns an agent may take in one step.">
              <NumberField id={turnsField.id} testId="settings-agent-turns" value={form.agent_max_turns} onChange={(v) => set('agent_max_turns', v)} unit="turns" invalid={!!err('agent_max_turns')} describedby={describedBy(turnsField.descId, true, !!err('agent_max_turns'))} />
            </SettingRow>
            <SettingRow label="Check timeout" htmlFor={ctField.id} descId={ctField.descId} error={err('check_timeout_min')} help="The longest a check script may run. A timeout counts as a failed check.">
              <NumberField id={ctField.id} testId="settings-check-timeout" inputMode="decimal" value={form.check_timeout_min} onChange={(v) => set('check_timeout_min', v)} unit="minutes" invalid={!!err('check_timeout_min')} describedby={describedBy(ctField.descId, true, !!err('check_timeout_min'))} />
            </SettingRow>
            <SettingRow label="Run cost cap" htmlFor={costField.id} descId={costField.descId} error={err('run_max_cost_usd')} help="A run fails once agents have spent this much, and each step gets only the remaining budget.">
              <NumberField id={costField.id} testId="settings-cost-cap" inputMode="decimal" value={form.run_max_cost_usd} onChange={(v) => set('run_max_cost_usd', v)} unit="USD" invalid={!!err('run_max_cost_usd')} describedby={describedBy(costField.descId, true, !!err('run_max_cost_usd'))} />
            </SettingRow>
            <SettingRow label="Run max duration" htmlFor={durField.id} descId={durField.descId} error={err('run_max_duration_h')} help="Wall-clock limit for a whole run, from start to PR.">
              <NumberField id={durField.id} testId="settings-max-duration" inputMode="decimal" value={form.run_max_duration_h} onChange={(v) => set('run_max_duration_h', v)} unit="hours" invalid={!!err('run_max_duration_h')} describedby={describedBy(durField.descId, true, !!err('run_max_duration_h'))} />
            </SettingRow>
          </SectionCard>

          <HealthSection />
        </div>
      </div>

      {/* sticky save bar; on mobile it rides above the bottom tab bar */}
      {dirty && (
        <div
          data-testid="settings-save-bar"
          role="region"
          aria-label="Unsaved changes"
          className="sticky bottom-0 z-20 -mx-4 mt-8 border-t bg-background/90 px-4 py-3 backdrop-blur-md animate-in fade-in-0 slide-in-from-bottom-2 sm:-mx-6 sm:px-6 max-md:bottom-[calc(3.5rem+env(safe-area-inset-bottom))]"
        >
          <div className="mx-auto flex max-w-5xl flex-col gap-2 sm:flex-row sm:items-center sm:justify-end sm:gap-3">
            <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground sm:mr-auto">
              <span aria-hidden className={cn('size-1.5 rounded-full', errorCount > 0 ? 'bg-destructive' : 'bg-status-warn')} />
              {errorCount > 0 ? `${errorCount} ${errorCount === 1 ? 'field needs' : 'fields need'} attention` : 'Unsaved changes'}
            </p>
            <div className="grid grid-cols-2 gap-2 sm:flex">
              <Button type="button" variant="outline" data-testid="settings-discard" className="h-11 sm:h-9" disabled={save.isPending} onClick={() => { setForm(base); setShowErrors(false) }}>
                Discard
              </Button>
              <Button type="submit" data-testid="settings-save" className="h-11 sm:h-9" disabled={save.isPending}>
                {save.isPending && <LoaderCircleIcon className="animate-spin" />}
                Save changes
              </Button>
            </div>
          </div>
        </div>
      )}

      <AlertDialog open={blocker.state === 'blocked'} onOpenChange={(o) => !o && blocker.state === 'blocked' && blocker.reset()}>
        <AlertDialogContent data-testid="settings-leave-dialog">
          <AlertDialogHeader>
            <AlertDialogTitle>Discard unsaved changes?</AlertDialogTitle>
            <AlertDialogDescription>Your changes to the settings have not been saved.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel data-testid="settings-leave-stay">Keep editing</AlertDialogCancel>
            <AlertDialogAction variant="destructive" data-testid="settings-leave-confirm" onClick={() => blocker.state === 'blocked' && blocker.proceed()}>
              Discard and leave
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </form>
  )
}

function FormSkeleton() {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-6 md:grid-cols-[11rem_minmax(0,1fr)] md:gap-10" aria-busy="true" aria-label="Loading settings">
      <div className="flex gap-2 md:flex-col">
        {Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-8 w-24 md:w-full" />)}
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-10">
        {[2, 3].map((rows) => (
          <div key={rows} className="space-y-3">
            <Skeleton className="h-5 w-32" />
            <div className="divide-y rounded-xl border bg-card">
              {Array.from({ length: rows }, (_, i) => (
                <div key={i} className="grid gap-3 p-5 md:grid-cols-[1fr_19rem]">
                  <div className="space-y-2"><Skeleton className="h-4 w-40" /><Skeleton className="h-3.5 w-3/4" /></div>
                  <Skeleton className="h-9 w-full" />
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

export default function SettingsPage() {
  const settings = useQuery({ queryKey: qk.settings, queryFn: api.getSettings })
  const runtime = useQuery({ queryKey: qk.runtime, queryFn: api.getRuntime, staleTime: 10_000 })

  return (
    <div className={cn('min-h-dvh', TAB_BAR_PAD)}>
      <SiteHeader />
      <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6 sm:py-10">
        <div className="mb-6 md:mb-8">
          <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
          <p className="mt-1 text-sm text-muted-foreground">How mifal connects to GitHub, runs agents and keeps costs in check.</p>
        </div>
        {settings.isPending ? (
          <FormSkeleton />
        ) : settings.isError ? (
          <div role="alert" data-testid="settings-error" className="flex flex-col items-center rounded-2xl border bg-card px-6 py-14 text-center">
            <div className="mb-4 grid size-11 place-items-center rounded-full bg-destructive/10 text-destructive">
              <TriangleAlertIcon className="size-5" />
            </div>
            <h2 className="text-base font-semibold">Couldn’t load settings</h2>
            <p className="mt-1 max-w-sm text-sm text-muted-foreground">{(settings.error as Error).message || 'The server did not respond.'}</p>
            <Button variant="outline" className="mt-5 max-md:h-11" onClick={() => void settings.refetch()} disabled={settings.isFetching}>
              <RotateCwIcon className={settings.isFetching ? 'animate-spin' : ''} /> Retry
            </Button>
          </div>
        ) : (
          <FormBody data={settings.data} detectedRepo={runtime.data?.repo ?? null} />
        )}
      </main>
    </div>
  )
}
