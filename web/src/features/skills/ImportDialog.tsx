import { Hint } from '@/components/hint'
import { useAutoFocus } from '@/hooks/use-mobile'
import { CheckCircle2Icon, DownloadIcon, Loader2Icon, SearchIcon, TriangleAlertIcon } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useDebounced } from '@/features/repos/PathField'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import type { SkillCandidate, SkillHubResult, SkillImportPreview, SkillImportResult, SkillSource } from '@/lib/api/types'
import { HUB_MIN_QUERY, useHubSearch, useImportSkills, usePreviewSkillImport } from './hooks'

type Tab = 'github' | 'local' | 'hub'

function Picker({ preview, picked, setPicked, disabled }: {
  preview: SkillImportPreview; picked: Set<string>; setPicked: (s: Set<string>) => void; disabled: boolean
}) {
  const all = preview.candidates
  const toggle = (c: SkillCandidate) => {
    const next = new Set(picked)
    if (next.has(c.path)) next.delete(c.path)
    else next.add(c.path)
    setPicked(next)
  }
  if (all.length === 0) {
    return <p data-testid="import-empty" className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">No folder with a SKILL.md was found here.</p>
  }
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between text-sm">
        <span className="text-muted-foreground">{picked.size} of {all.length} selected</span>
        <Button type="button" variant="ghost" size="sm" className="max-md:h-11" disabled={disabled} onClick={() => setPicked(picked.size === all.length ? new Set() : new Set(all.map((c) => c.path)))}>
          {picked.size === all.length ? 'Select none' : 'Select all'}
        </Button>
      </div>
      <ul className="max-h-72 space-y-1.5 overflow-y-auto" data-testid="import-candidates">
        {all.map((c) => (
          <li key={c.path}>
            <label className="flex cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors hover:bg-muted/50 has-[:checked]:border-brand/60 has-[:checked]:bg-brand/5 max-md:min-h-11">
              <input type="checkbox" className="mt-1 size-4 shrink-0 accent-[var(--brand)]" checked={picked.has(c.path)} disabled={disabled} onChange={() => toggle(c)} aria-label={c.name} />
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-x-2 text-sm font-medium">
                  <span className="break-words">{c.name}</span>
                  {c.origin && c.origin !== 'user' && <span className="text-xs font-normal text-muted-foreground">plugin {c.origin}</span>}
                  {c.already_imported && <span className="text-xs font-normal text-muted-foreground">already imported</span>}
                </span>
                {c.description && <span className="mt-0.5 line-clamp-2 block text-xs text-muted-foreground">{c.description}</span>}
                <Hint text={c.path}><span className="mt-0.5 block truncate font-mono text-[11px] text-muted-foreground">{c.path}</span></Hint>
              </span>
            </label>
          </li>
        ))}
      </ul>
      {preview.notes.map((n) => <p key={n} className="text-xs text-muted-foreground">{n}</p>)}
    </div>
  )
}

const hubMeta = (r: SkillHubResult) => [r.author && `by ${r.author}`, r.source_name, r.version && `v${r.version}`].filter(Boolean).join(' · ')

function HubSearch({ disabled, onPick, picking }: { disabled: boolean; onPick: (slug: string) => void; picking: string | null }) {
  const autoFocusOk = useAutoFocus()
  const [text, setText] = useState('')
  const q = useDebounced(text.trim(), 300)
  const search = useHubSearch(q)
  const typing = text.trim() !== q
  const short = q.length < HUB_MIN_QUERY
  return (
    <div className="space-y-3" data-testid="hub-search">
      <Input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search skills-hub.ai" aria-label="Search skills-hub.ai" className="max-md:h-11" autoFocus={autoFocusOk} disabled={disabled} />
      {short && <p className="text-sm text-muted-foreground" data-testid="hub-hint">Type at least {HUB_MIN_QUERY} characters to search skills-hub.ai.</p>}
      {!short && (typing || search.isFetching) && (
        <p className="flex items-center gap-2 text-sm text-muted-foreground" aria-live="polite" data-testid="hub-loading"><Loader2Icon className="size-4 animate-spin" /> Searching…</p>
      )}
      {!short && !typing && search.isError && (
        <div role="alert" data-testid="hub-error" className="flex flex-wrap items-start gap-2 text-sm text-destructive">
          <TriangleAlertIcon aria-hidden className="mt-0.5 size-4 shrink-0" />
          <span className="min-w-0 flex-1 break-words">{search.error.message}</span>
          <Button type="button" variant="outline" size="sm" className="max-md:h-11" onClick={() => void search.refetch()}>Retry</Button>
        </div>
      )}
      {!short && !typing && !search.isFetching && search.data && search.data.results.length === 0 && (
        <p data-testid="hub-empty" role="status" className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">No skills match “{q}”.</p>
      )}
      {!short && !search.isError && search.data && search.data.results.length > 0 && (
        <ul className="max-h-72 space-y-1.5 overflow-y-auto" data-testid="hub-results">
          {search.data.results.map((r) => (
            <li key={r.slug} className="flex items-start gap-3 rounded-lg border p-3">
              <span className="min-w-0 flex-1">
                <span className="block break-words text-sm font-medium">{r.name}</span>
                {r.description && <span className="mt-0.5 line-clamp-2 block text-xs text-muted-foreground">{r.description}</span>}
                <Hint text={hubMeta(r)}><span className="mt-0.5 block truncate text-[11px] text-muted-foreground">{hubMeta(r)}</span></Hint>
              </span>
              <Button type="button" size="sm" className="max-md:h-11" disabled={disabled} aria-label={`Import ${r.name}`} onClick={() => onPick(r.slug)}>
                {picking === r.slug ? <Loader2Icon className="animate-spin" /> : <DownloadIcon />} Import
              </Button>
            </li>
          ))}
        </ul>
      )}
      {!short && !search.isError && search.data && search.data.results.length > 0 && (
        <p className="sr-only" role="status">{search.data.results.length} results</p>
      )}
      {!short && !search.isError && search.data?.has_more && (
        <p className="text-xs text-muted-foreground">Showing the first {search.data.results.length}. Refine your search to see more.</p>
      )}
    </div>
  )
}

function Result({ result }: { result: SkillImportResult }) {
  const ref = useRef<HTMLDivElement>(null)
  // the result can sit below a tall list on a short phone screen: bring it into view
  useEffect(() => { ref.current?.scrollIntoView?.({ block: 'nearest' }) }, [])
  return (
    <div ref={ref} className="space-y-3" data-testid="import-result" role="status">
      {result.imported.length > 0 && (
        <p className="flex items-start gap-2 text-sm"><CheckCircle2Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-emerald-600" />
          Imported {result.imported.map((s) => s.label).join(', ')}. They stay inactive until you add them to a scope.</p>
      )}
      {result.unchanged.length > 0 && (
        <p className="text-sm text-muted-foreground">Already up to date: {result.unchanged.map((s) => s.label).join(', ')}.</p>
      )}
      {result.failed.map((f) => (
        <p key={f.path} className="flex items-start gap-2 text-sm text-destructive" data-testid="import-failed">
          <TriangleAlertIcon aria-hidden className="mt-0.5 size-4 shrink-0" /><span className="min-w-0 break-words"><span className="font-mono">{f.path}</span>: {f.error}</span>
        </p>
      ))}
    </div>
  )
}

export function ImportDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const autoFocusOk = useAutoFocus()
  const [tab, setTab] = useState<Tab>('github')
  const [url, setUrl] = useState('')
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [source, setSource] = useState<SkillSource | null>(null)
  const previewM = usePreviewSkillImport()
  const importM = useImportSkills()
  const { mutate: runPreview, reset: resetPreview } = previewM

  const list = (src: SkillSource) => {
    setSource(src)
    setPicked(new Set())
    runPreview(src)
  }
  // the machine tab lists on its own: there is nothing to type
  useEffect(() => {
    if (open && tab === 'local') {
      const src: SkillSource = { kind: 'local' }
      setSource(src)
      setPicked(new Set())
      runPreview(src)
    }
  }, [open, tab, runPreview])
  // a fresh dialog every time it opens
  useEffect(() => {
    if (!open) { setTab('github'); setUrl(''); setPicked(new Set()); setSource(null); resetPreview(); importM.reset() }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset on close only
  }, [open])

  const busy = importM.isPending
  const errRef = useRef<HTMLParagraphElement>(null)
  useEffect(() => { if (importM.isError) errRef.current?.scrollIntoView?.({ block: 'nearest' }) }, [importM.isError])
  const preview = previewM.data
  const switchTab = (next: Tab) => { if (!busy) { setTab(next); setSource(null); setPicked(new Set()); resetPreview(); importM.reset() } }

  return (
    <ResponsiveModal open={open} onOpenChange={(o) => { if (!busy) onOpenChange(o) }} title="Import skills" description="Skills are copied as snapshots. Nothing runs until you turn a skill on." wide>
      <div className="space-y-4" data-testid="import-dialog">
        <Tabs value={tab} onValueChange={(v) => switchTab(v as Tab)}>
          <TabsList className="w-full sm:w-fit">
            <TabsTrigger value="github" className="max-md:h-9 max-md:flex-1" data-testid="import-tab-github">GitHub</TabsTrigger>
            <TabsTrigger value="hub" className="max-md:h-9 max-md:flex-1" data-testid="import-tab-hub">skills-hub.ai</TabsTrigger>
            <TabsTrigger value="local" className="max-md:h-9 max-md:flex-1" data-testid="import-tab-local">From this machine</TabsTrigger>
          </TabsList>
        </Tabs>

        {tab === 'github' && (
          <form className="flex flex-col gap-2 sm:flex-row" onSubmit={(e) => { e.preventDefault(); if (url.trim()) list({ kind: 'github', url: url.trim() }) }}>
            <Input
              value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://github.com/owner/repo/tree/main/skills"
              aria-label="GitHub URL" disabled={busy} className="max-md:h-11" autoFocus={autoFocusOk}
            />
            <Button type="submit" className="max-md:h-11" disabled={!url.trim() || previewM.isPending || busy}>
              {previewM.isPending ? <Loader2Icon className="animate-spin" /> : <SearchIcon />} List skills
            </Button>
          </form>
        )}

        {tab === 'hub' && (
          <HubSearch disabled={busy} picking={busy ? [...picked][0] ?? null : null} onPick={(slug) => { setPicked(new Set([slug])); importM.mutate({ source: { kind: 'hub' }, picks: [slug] }) }} />
        )}

        {previewM.isPending && tab === 'local' && <p className="flex items-center gap-2 text-sm text-muted-foreground" aria-live="polite"><Loader2Icon className="size-4 animate-spin" /> Looking in ~/.claude…</p>}
        {previewM.isError && (
          <p role="alert" data-testid="import-error" className="flex items-start gap-2 text-sm text-destructive"><TriangleAlertIcon aria-hidden className="mt-0.5 size-4 shrink-0" />{previewM.error.message}</p>
        )}
        {preview && !importM.data && <Picker preview={preview} picked={picked} setPicked={setPicked} disabled={busy} />}
        {busy && (
          <p data-testid="import-progress" role="status" className="flex items-center gap-2 rounded-lg bg-muted p-3 text-sm">
            <Loader2Icon aria-hidden className="size-4 shrink-0 animate-spin" />
            Copying {picked.size === 1 ? 'the skill' : `${picked.size} skills`} and writing the summaries. Please wait, this cannot be cancelled.
          </p>
        )}
        {importM.isError && (
          <p role="alert" ref={errRef} data-testid="import-error" className="flex items-start gap-2 text-sm text-destructive"><TriangleAlertIcon aria-hidden className="mt-0.5 size-4 shrink-0" />{importM.error.message}</p>
        )}
        {importM.data && <Result result={importM.data} />}

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <Button type="button" variant="outline" className="max-md:h-11" disabled={busy} onClick={() => onOpenChange(false)}>{importM.data ? 'Close' : 'Cancel'}</Button>
          {importM.data && importM.data.failed.length > 0 && (
            <Button type="button" variant="outline" className="max-md:h-11" data-testid="import-retry" disabled={busy} onClick={() => importM.reset()}>
              Try again
            </Button>
          )}
          {!importM.data && tab !== 'hub' && (
            <Button
              type="button" className="max-md:h-11" data-testid="import-submit"
              disabled={busy || picked.size === 0 || source == null}
              onClick={() => source && importM.mutate({ source, picks: [...picked] })}
            >
              {busy ? <Loader2Icon className="animate-spin" /> : <DownloadIcon />} Import{picked.size > 0 ? ` ${picked.size}` : ''}
            </Button>
          )}
        </div>
      </div>
    </ResponsiveModal>
  )
}
