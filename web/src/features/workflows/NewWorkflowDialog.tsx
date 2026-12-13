import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { useAutoFocus } from '@/hooks/use-mobile'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CopyIcon, DownloadIcon, FileIcon, LoaderCircleIcon, PlusIcon, SparklesIcon } from 'lucide-react'
import { useNavigate } from 'react-router'
import { toast } from 'sonner'
import { create } from 'zustand'
import { ResponsiveModal } from '@/components/responsive-modal'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select, SelectContent, SelectItem, SelectSeparator, SelectTrigger, SelectValue } from '@/components/ui/select'
import { api, HttpError, qk } from '@/lib/api/client'
import { WORKFLOW_ID_RE, type CreateWorkflowRequest, type WorkflowTemplateInfo, type WorkflowType } from '@/lib/api/types'
import { useOptionalRepoId, useRepoId, workflowEditorPath } from '@/lib/repo'
import { cn } from '@/lib/utils'
import { WorkflowTypeIcon } from '@/lib/workflow-style'
import { useTypeMap, useWorkflows, useWorkflowTypes, slugify } from './hooks'
import { EMPTY_SOURCE, SourcePicker, useImportSource, type ImportSource } from './SourcePicker'
import { TemplateThumbnail } from './TemplateThumbnail'
import { EMPTY_TYPE_DRAFT, TypeFields, type TypeDraft } from './TypePicker'

export type StartFrom = 'template' | 'empty' | 'copy' | 'import'

export interface NewWorkflowOptions {
  /** preselected type id */
  type?: string
  source?: StartFrom
  /** prefilled name (the id follows it) */
  name?: string
  description?: string
  /** with source 'copy': the workflow to copy */
  copyFrom?: string
}

interface DialogState {
  isOpen: boolean
  opts: NewWorkflowOptions
  /** bumps on every open so the form resets even when it is re-opened with the same options */
  nonce: number
  open: (opts?: NewWorkflowOptions) => void
  close: () => void
}

export const useNewWorkflowDialog = create<DialogState>((set) => ({
  isOpen: false,
  opts: {},
  nonce: 0,
  open: (opts = {}) => set((s) => ({ isOpen: true, opts, nonce: s.nonce + 1 })),
  close: () => set({ isOpen: false }),
}))

export const openNewWorkflow = (opts?: NewWorkflowOptions) => useNewWorkflowDialog.getState().open(opts)

const NEW_TYPE = '__new_type__'
const MAX_NAME = 80
const MAX_DESC = 200

export function validateId(id: string, existing: string[]): string | null {
  if (!id) return null
  if (id.length > 64) return 'The id can be at most 64 characters.'
  if (!WORKFLOW_ID_RE.test(id)) return 'Use lowercase letters, numbers and dashes, starting with a letter or number.'
  if (existing.includes(id)) return `A workflow with the id “${id}” already exists.`
  return null
}

/** Mounted once in RootLayout; only renders inside a repo (its queries and navigation are repo-scoped). */
export function NewWorkflowDialog() {
  const repo = useOptionalRepoId()
  return repo ? <NewWorkflowDialogInner key={repo} /> : null
}

function NewWorkflowDialogInner() {
  const { isOpen, close, opts, nonce } = useNewWorkflowDialog()
  const repo = useRepoId()
  return (
    <ResponsiveModal
      open={isOpen}
      onOpenChange={(o) => !o && close()}
      title="New workflow"
      description="Name it, pick a type, then choose a starting point. It starts inactive."
    >
      {isOpen && <NewWorkflowForm key={nonce} repo={repo} opts={opts} onClose={close} />}
    </ResponsiveModal>
  )
}

const SOURCES: { value: StartFrom; title: string; text: string; icon: typeof FileIcon }[] = [
  { value: 'template', title: 'Template', icon: SparklesIcon, text: 'The starting flow of this type, ready to adjust.' },
  { value: 'empty', title: 'Empty', icon: FileIcon, text: 'A blank canvas: Start → End. Build the graph yourself.' },
  { value: 'copy', title: 'Copy of…', icon: CopyIcon, text: 'Duplicate the latest version of a workflow in this repo.' },
  { value: 'import', title: 'Import from another repo', icon: DownloadIcon, text: 'Bring a workflow along with the agents and checks it uses.' },
]

function NewWorkflowForm({ repo, opts, onClose }: { repo: string; opts: NewWorkflowOptions; onClose: () => void }) {
  const autoFocusOk = useAutoFocus()
  const uid = useId()
  const qc = useQueryClient()
  const navigate = useNavigate()
  const typesQ = useWorkflowTypes()
  const types = typesQ.data ?? []
  const typeMap = useTypeMap()
  const workflows = useWorkflows(repo).data ?? []
  const existingIds = useMemo(() => workflows.map((w) => w.meta.id), [workflows])

  const [name, setName] = useState(opts.name ?? '')
  const [id, setId] = useState(slugify(opts.name ?? ''))
  const [idTouched, setIdTouched] = useState(false)
  const [description, setDescription] = useState(opts.description ?? '')
  const [typeId, setTypeId] = useState<string | null>(opts.type ?? null)
  const [startFrom, setStartFrom] = useState<StartFrom | null>(opts.source ?? null)
  const [copyFrom, setCopyFrom] = useState<string | null>(opts.copyFrom ?? null)
  const [src, setSrc] = useState<ImportSource>(EMPTY_SOURCE)
  const [creatingType, setCreatingType] = useState(false)
  const [typeDraft, setTypeDraft] = useState<TypeDraft>(EMPTY_TYPE_DRAFT)
  const [typeError, setTypeError] = useState<string | null>(null)
  const [showErrors, setShowErrors] = useState(false)
  const [idConflict, setIdConflict] = useState<string | null>(null)
  const [templateId, setTemplateId] = useState<string | null>(null)
  const [templateError, setTemplateError] = useState<string | null>(null)

  // type: preselected → else `dev` → else the first one, once the types are loaded
  const effectiveTypeId = typeId && typeMap.has(typeId) ? typeId : typeMap.has('dev') ? 'dev' : (types[0]?.id ?? null)
  const type: WorkflowType | undefined = effectiveTypeId ? typeMap.get(effectiveTypeId) : undefined
  // start from: template when the type has one, else empty
  const wanted = startFrom ?? (type?.has_template ? 'template' : 'empty')
  const effectiveStart: StartFrom = wanted === 'template' && type && !type.has_template ? 'empty' : wanted
  const templatesQ = useQuery({
    queryKey: qk.workflowTemplates(effectiveTypeId ?? ''),
    queryFn: () => api.listWorkflowTemplates(effectiveTypeId!),
    enabled: !!effectiveTypeId && effectiveStart === 'template',
    staleTime: 60_000,
  })
  const templates = templatesQ.data ?? []
  // exactly one → preselected; several → the type's first (lowest order) until the user picks another
  const effectiveTemplate = templates.find((t) => t.id === templateId) ?? templates[0] ?? null
  const effectiveCopy = copyFrom && existingIds.includes(copyFrom) ? copyFrom : (workflows[0]?.meta.id ?? null)

  const importing = effectiveStart === 'import'
  const source = useImportSource(repo, src, importing)

  // importing: prefill name/description/type from the picked workflow until the user wrote their own
  const pickedId = importing ? source.workflow?.meta.id : null
  const pickedMeta = importing ? source.workflow?.meta : undefined
  useEffect(() => {
    if (!pickedMeta) return
    setName((n) => (n ? n : pickedMeta.name))
    setId((i) => (i ? i : slugify(pickedMeta.name)))
    setDescription((d) => (d ? d : pickedMeta.description))
    setTypeId((t) => (t ?? (typeMap.has(pickedMeta.type) ? pickedMeta.type : t)))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pickedId])

  const onName = (v: string) => {
    setName(v)
    if (!idTouched) setId(slugify(v))
    setIdConflict(null)
  }

  const nameErr = !name.trim() ? 'Give the workflow a name.' : name.length > MAX_NAME ? `At most ${MAX_NAME} characters.` : null
  const idErr = !id ? 'The id is required.' : (validateId(id, existingIds) ?? (idConflict === id ? `A workflow with the id “${id}” already exists.` : null))
  const descErr = !description.trim() ? 'Describe what this workflow is for.' : description.length > MAX_DESC ? `At most ${MAX_DESC} characters.` : null
  const sourceErr =
    effectiveStart === 'template' && templatesQ.isSuccess && templates.length === 0 ? 'This type has no templates yet. Start from Empty instead.'
    : effectiveStart === 'copy' && !effectiveCopy ? 'There is no workflow to copy yet.'
    : importing && !source.ready ? 'Pick a workflow to import.'
    : null
  const invalid = !!(nameErr || idErr || descErr || sourceErr || !effectiveTypeId || creatingType)

  const createType = useMutation({
    mutationFn: () => api.createWorkflowType({ name: typeDraft.name.trim(), icon: typeDraft.icon, color: typeDraft.color }),
    onSuccess: (t) => {
      qc.setQueryData<WorkflowType[]>(qk.workflowTypes, (old = []) => [...old.filter((x) => x.id !== t.id), t])
      void qc.invalidateQueries({ queryKey: qk.workflowTypes })
      setTypeId(t.id)
      setCreatingType(false)
      setTypeDraft(EMPTY_TYPE_DRAFT)
      setTypeError(null)
    },
    onError: (e: Error) => setTypeError(e.message),
  })

  const create = useMutation({
    mutationFn: () => {
      const base = { id, name: name.trim(), description: description.trim(), type: effectiveTypeId! }
      let body: CreateWorkflowRequest
      if (effectiveStart === 'copy') body = { ...base, source: 'copy', copy_from: effectiveCopy! }
      else if (importing) body = { ...base, source: 'import', from_repo: source.resolved.repo!, from_workflow: source.resolved.workflow!, from_version: source.resolved.version }
      else if (effectiveStart === 'template') body = { ...base, source: 'template', ...(effectiveTemplate ? { template: effectiveTemplate.id } : {}) }
      else body = { ...base, source: 'empty' }
      return api.createWorkflow(repo, body)
    },
    onSuccess: (detail) => {
      void qc.invalidateQueries({ queryKey: qk.workflows(repo) })
      void qc.invalidateQueries({ queryKey: qk.repos })
      if (importing) {
        void qc.invalidateQueries({ queryKey: qk.agents(repo) })
        void qc.invalidateQueries({ queryKey: qk.checks(repo) })
      }
      const skipped = detail.import_skipped ?? []
      toast.success(`Created ${detail.meta.name}`, {
        description: skipped.length ? `Kept your existing ${skipped.join(', ')} (different content).` : 'It is inactive until you publish and activate a version.',
      })
      onClose()
      navigate(workflowEditorPath(repo, detail.meta.id))
    },
    onError: (e: Error) => {
      if (e instanceof HttpError && e.status === 409) setIdConflict(id)
      else if (e instanceof HttpError && e.status === 422 && JSON.stringify(e.body ?? e.message).includes('unknown_template')) {
        setTemplateError('That template no longer exists. Pick another one or start from Empty.')
        void qc.invalidateQueries({ queryKey: qk.workflowTemplates(effectiveTypeId ?? '') })
      }
      else toast.error('Could not create workflow', { description: e.message })
    },
  })

  const submit = (e?: React.FormEvent) => {
    e?.preventDefault()
    setShowErrors(true)
    if (invalid || create.isPending) return
    create.mutate()
  }

  const label = 'text-sm font-medium'
  const typeItems = types.map((t) => ({ value: t.id, label: t.name }))
  const wfItems = workflows.map((w) => ({ value: w.meta.id, label: w.meta.name }))

  return (
    <form onSubmit={submit} noValidate data-testid="new-workflow-form" className="grid gap-4 md:-mx-1 md:max-h-[min(72dvh,42rem)] md:overflow-y-auto md:px-1 md:py-0.5">
      <div className="grid gap-1.5">
        <label htmlFor={`${uid}-name`} className={label}>Name</label>
        <Input
          id={`${uid}-name`}
          data-testid="new-workflow-name"
          value={name}
          autoFocus={autoFocusOk}
          autoComplete="off"
          maxLength={MAX_NAME + 20}
          placeholder="Bug triage"
          aria-invalid={(showErrors && !!nameErr) || undefined}
          onChange={(e) => onName(e.target.value)}
          className="h-10 md:h-9"
        />
        {showErrors && nameErr && <p role="alert" className="text-xs text-destructive">{nameErr}</p>}
      </div>

      <div className="grid gap-1.5">
        <label htmlFor={`${uid}-id`} className={label}>ID</label>
        <Input
          id={`${uid}-id`}
          data-testid="new-workflow-id"
          value={id}
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          aria-invalid={((showErrors || id !== '') && !!idErr) || undefined}
          aria-describedby={`${uid}-id-hint`}
          onChange={(e) => { setId(e.target.value.trim().toLowerCase()); setIdTouched(true); setIdConflict(null) }}
          className="h-10 font-mono text-[15px] md:h-9 md:text-sm"
        />
        <p id={`${uid}-id-hint`} role={(showErrors || id !== '') && idErr ? 'alert' : undefined} className={cn('text-xs', (showErrors || id !== '') && idErr ? 'text-destructive' : 'text-muted-foreground')}>
          {(showErrors || id !== '') && idErr ? idErr : 'Used in URLs and the mifal:wf:<id> label. Fixed once created.'}
        </p>
      </div>

      <div className="grid gap-1.5">
        <label htmlFor={`${uid}-desc`} className={label}>Description</label>
        <Input
          id={`${uid}-desc`}
          data-testid="new-workflow-description"
          value={description}
          autoComplete="off"
          placeholder="Plan, code, check and review GitHub issues"
          aria-invalid={(showErrors && !!descErr) || undefined}
          onChange={(e) => setDescription(e.target.value)}
          className="h-10 md:h-9"
        />
        {showErrors && descErr && <p role="alert" className="text-xs text-destructive">{descErr}</p>}
      </div>

      <div className="grid gap-1.5">
        <label id={`${uid}-type`} className={label}>Type</label>
        <Select
          value={effectiveTypeId ?? ''}
          items={typeItems}
          onValueChange={(v) => {
            if (v === NEW_TYPE) { setCreatingType(true); return }
            setTypeId(v as string)
            setCreatingType(false)
          }}
        >
          <SelectTrigger aria-labelledby={`${uid}-type`} data-testid="new-workflow-type" className="h-10 w-full md:h-9">
            <SelectValue placeholder={typesQ.isPending ? 'Loading…' : 'Choose a type'}>
              {(v: string) => {
                const t = typeMap.get(v)
                return t ? <><WorkflowTypeIcon type={t} />{t.name}</> : null
              }}
            </SelectValue>
          </SelectTrigger>
          <SelectContent alignItemWithTrigger={false}>
            {types.map((t) => (
              <SelectItem key={t.id} value={t.id} data-testid={`type-option-${t.id}`} className="min-h-11 md:min-h-0">
                <WorkflowTypeIcon type={t} />{t.name}
              </SelectItem>
            ))}
            <SelectSeparator />
            <SelectItem value={NEW_TYPE} data-testid="type-option-new" className="min-h-11 md:min-h-0">
              <PlusIcon />New type…
            </SelectItem>
          </SelectContent>
        </Select>
        {creatingType && (
          <div data-testid="new-type-form" className="mt-1 grid gap-4 rounded-lg border bg-muted/30 p-3">
            <TypeFields
              value={typeDraft}
              onChange={(v) => { setTypeDraft(v); setTypeError(null) }}
              nameError={typeError}
              autoFocus={autoFocusOk}
              testIdPrefix="new-type"
            />
            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <Button type="button" variant="ghost" size="sm" className="max-md:h-11" onClick={() => { setCreatingType(false); setTypeError(null) }}>Cancel</Button>
              <Button
                type="button"
                size="sm"
                className="max-md:h-11"
                data-testid="new-type-create"
                disabled={!typeDraft.name.trim() || createType.isPending}
                onClick={() => createType.mutate()}
              >
                {createType.isPending && <LoaderCircleIcon className="animate-spin" />} Create type
              </Button>
            </div>
          </div>
        )}
      </div>

      <div role="radiogroup" aria-label="Start from" className="grid gap-2">
        <span className={label}>Start from</span>
        {SOURCES.filter((s) => (s.value === 'template' ? !!type?.has_template : s.value === 'copy' ? workflows.length > 0 : true)).map((s) => {
          const selected = effectiveStart === s.value
          return (
            <button
              key={s.value}
              type="button"
              role="radio"
              aria-checked={selected}
              data-testid={`new-workflow-source-${s.value}`}
              data-selected={selected}
              onClick={() => { setStartFrom(s.value); setTemplateError(null) }}
              className={cn(
                'flex flex-col items-start gap-1 rounded-lg border p-3 text-left transition-colors outline-none max-md:min-h-11',
                'hover:bg-muted/60 focus-visible:ring-3 focus-visible:ring-ring/40',
                selected ? 'border-brand bg-brand/5 ring-1 ring-brand' : 'border-border',
              )}
            >
              <span className="flex w-full flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium">
                <s.icon className={cn('size-4 shrink-0', selected ? 'text-brand' : 'text-muted-foreground')} />
                {s.title}
                {s.value === 'template' && <Badge variant="secondary" className="h-4 shrink-0 px-1.5 text-[10px]">Recommended</Badge>}
              </span>
              <span className="text-xs leading-snug text-muted-foreground">{s.text}</span>
            </button>
          )
        })}
      </div>

      {type && !type.has_template && (
        <p data-testid="no-templates" className="-mt-2 text-xs text-muted-foreground">No templates for this type yet.</p>
      )}

      {effectiveStart === 'template' && (
        <TemplatePicker
          query={templatesQ}
          templates={templates}
          selected={effectiveTemplate?.id ?? null}
          onSelect={(tid) => { setTemplateId(tid); setTemplateError(null) }}
          error={templateError}
        />
      )}

      {effectiveStart === 'copy' && effectiveCopy && (
        <div className="grid gap-1.5">
          <label id={`${uid}-copy`} className={label}>Copy of</label>
          <Select value={effectiveCopy} items={wfItems} onValueChange={(v) => setCopyFrom(v as string)}>
            <SelectTrigger aria-labelledby={`${uid}-copy`} data-testid="new-workflow-copy" className="h-10 w-full md:h-9">
              <SelectValue>
                {(v: string) => {
                  const w = workflows.find((x) => x.meta.id === v)
                  return w ? <><WorkflowTypeIcon type={typeMap.get(w.meta.type)} />{w.meta.name}</> : null
                }}
              </SelectValue>
            </SelectTrigger>
            <SelectContent alignItemWithTrigger={false}>
              {workflows.map((w) => (
                <SelectItem key={w.meta.id} value={w.meta.id} className="min-h-11 md:min-h-0">
                  <WorkflowTypeIcon type={typeMap.get(w.meta.type)} />{w.meta.name}
                  <span className="font-mono text-xs text-muted-foreground">{w.latest_version != null ? `v${w.latest_version}` : 'draft only'}</span>
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      )}

      {importing && <SourcePicker value={src} onChange={setSrc} source={source} />}
      {showErrors && sourceErr && <p role="alert" className="text-xs text-destructive">{sourceErr}</p>}

      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button type="button" variant="ghost" className="max-md:h-11" onClick={onClose}>Cancel</Button>
        <Button type="submit" data-testid="new-workflow-submit" disabled={create.isPending} className="max-md:h-11">
          {create.isPending && <LoaderCircleIcon className="animate-spin" />}
          Create workflow
        </Button>
      </div>
    </form>
  )
}

function TemplatePicker({ query, templates, selected, onSelect, error }: {
  query: { isPending: boolean; isError: boolean; error: Error | null; refetch: () => unknown }
  templates: WorkflowTemplateInfo[]
  selected: string | null
  onSelect: (id: string) => void
  error: string | null
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([])
  const uid = useId()
  if (query.isPending) {
    return (
      <div aria-busy="true" aria-label="Loading templates" data-testid="templates-loading" className="grid gap-2 sm:grid-cols-2">
        {[0, 1].map((i) => <div key={i} className="h-28 animate-pulse rounded-lg bg-muted" />)}
      </div>
    )
  }
  if (query.isError) {
    return (
      <div role="alert" data-testid="templates-error" className="flex flex-wrap items-center gap-2 rounded-lg border border-dashed p-3 text-sm text-muted-foreground">
        <span className="min-w-0 flex-1">Couldn’t load templates: {query.error?.message}. The type’s first template is used if you create now.</span>
        <Button type="button" size="sm" variant="outline" className="max-md:h-11" onClick={() => void query.refetch()}>Retry</Button>
      </div>
    )
  }
  if (templates.length === 0) return null
  const move = (from: number, delta: number) => {
    const next = (from + delta + templates.length) % templates.length
    onSelect(templates[next].id)
    refs.current[next]?.focus()
  }
  const onKeyDown = (e: React.KeyboardEvent, i: number) => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowDown') { e.preventDefault(); move(i, 1) }
    else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp') { e.preventDefault(); move(i, -1) }
    else if (e.key === 'Home') { e.preventDefault(); move(i, -i) }
    else if (e.key === 'End') { e.preventDefault(); move(i, templates.length - 1 - i) }
  }
  return (
    <div className="grid gap-1.5">
      <span id={`${uid}-label`} className="text-sm font-medium">Choose a template</span>
      <div role="radiogroup" aria-labelledby={`${uid}-label`} data-testid="template-list" className="grid gap-2 sm:grid-cols-2">
        {templates.map((t, i) => {
          const on = t.id === selected
          return (
            <button
              key={t.id}
              ref={(el) => { refs.current[i] = el }}
              type="button"
              role="radio"
              aria-checked={on}
              tabIndex={on ? 0 : -1}
              data-testid={`template-${t.id}`}
              data-selected={on}
              onClick={() => onSelect(t.id)}
              onKeyDown={(e) => onKeyDown(e, i)}
              className={cn(
                'flex min-w-0 flex-col gap-2 rounded-lg border p-3 text-left transition-colors outline-none max-md:min-h-11',
                'hover:bg-muted/60 focus-visible:ring-3 focus-visible:ring-ring/40',
                on ? 'border-brand bg-brand/5 ring-1 ring-brand' : 'border-border',
              )}
            >
              <span className="flex justify-center rounded-md bg-muted/50 py-1"><TemplateThumbnail graph={t.graph} className="max-w-full" /></span>
              <span className="flex min-w-0 items-baseline justify-between gap-2 text-sm font-medium">
                <span className="truncate">{t.name}</span>
                <span className="shrink-0 text-xs font-normal text-muted-foreground tabular-nums">{t.node_count} {t.node_count === 1 ? 'node' : 'nodes'}</span>
              </span>
              <span className="text-xs leading-snug text-muted-foreground">{t.description}</span>
            </button>
          )
        })}
      </div>
      {error && <p role="alert" data-testid="template-error" className="text-xs text-destructive">{error}</p>}
    </div>
  )
}
