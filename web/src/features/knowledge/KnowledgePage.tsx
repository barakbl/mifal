import { useEffect, useMemo, useRef, useState } from 'react'
import { BookOpenIcon, ExternalLinkIcon, FileTextIcon, GitPullRequestIcon, InboxIcon, LoaderCircleIcon } from 'lucide-react'
import { SiteHeader } from '@/components/site-header'
import { Button } from '@/components/ui/button'
import { Kbd } from '@/components/ui/kbd'
import { Skeleton } from '@/components/ui/skeleton'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { LoadError, PageHeader } from '@/features/settings/layout'
import type { KnowledgeItem, KnowledgeView } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { useKnowledge, useKnowledgeActions } from './hooks'
import { ItemCard } from './ItemCard'
import { groupItems, isDecidable, isEditable, isRejectable, type InboxTab } from './lib'
import { ProfileCard } from './ProfileCard'
import { useInboxKeys } from './useInboxKeys'

const EMPTY: Record<InboxTab, { title: string; text: string }> = {
  pending: { title: 'Nothing to review', text: 'After a run, mifal reads what happened and proposes what is worth remembering. It shows up here for you to approve.' },
  claude_md: { title: 'No notes for CLAUDE.md', text: 'Approve a note with the CLAUDE.md destination and it waits here until you open one pull request with all of them.' },
  history: { title: 'No history yet', text: 'Notes you approve or reject are listed here.' },
}

function EmptyTab({ tab }: { tab: InboxTab }) {
  const Icon = tab === 'claude_md' ? FileTextIcon : tab === 'history' ? BookOpenIcon : InboxIcon
  return (
    <div data-testid={`empty-${tab}`} className="flex flex-col items-center rounded-xl border border-dashed bg-card/50 px-6 py-12 text-center">
      <div aria-hidden className="mb-3 grid size-10 place-items-center rounded-full bg-muted text-muted-foreground"><Icon className="size-5" /></div>
      <h3 className="text-sm font-semibold">{EMPTY[tab].title}</h3>
      <p className="mt-1 max-w-sm text-sm text-balance text-muted-foreground">{EMPTY[tab].text}</p>
    </div>
  )
}

function InboxSkeleton() {
  return (
    <div className="space-y-3" aria-busy="true" aria-label="Loading the knowledge inbox">
      <Skeleton className="h-8 w-full sm:w-80" />
      {[0, 1].map((i) => (
        <div key={i} className="space-y-3 rounded-xl border bg-card p-5">
          <Skeleton className="h-5 w-2/3" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-4/5" />
          <Skeleton className="h-8 w-48" />
        </div>
      ))}
    </div>
  )
}

function PrBar({ view, items, pending, onOpen }: { view: KnowledgeView; items: KnowledgeItem[]; pending: boolean; onOpen: () => void }) {
  const n = items.length
  return (
    <div data-testid="pr-bar" className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl border bg-card px-4 py-3 shadow-[var(--shadow-card)] sm:px-5">
      <div className="min-w-0 flex-1 basis-56">
        <p className="text-sm font-medium">{n === 0 ? 'Nothing approved yet' : `${n} approved ${n === 1 ? 'note' : 'notes'} ready`}</p>
        <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">
          {view.claude_md_exists ? 'They are added to CLAUDE.md in one pull request. You merge it.' : 'This repo has no CLAUDE.md yet, so the pull request creates one.'}
        </p>
        {view.claude_md_pr && (
          <a href={view.claude_md_pr.url} target="_blank" rel="noreferrer" data-testid="open-pr-link" className="mt-1.5 inline-flex items-center gap-1 text-xs font-medium underline underline-offset-2">
            <GitPullRequestIcon className="size-3.5" aria-hidden /> PR #{view.claude_md_pr.number} is open <ExternalLinkIcon className="size-3" aria-hidden />
          </a>
        )}
      </div>
      <Button type="button" className="max-md:h-11 max-md:w-full" data-testid="open-pr" disabled={n === 0 || pending} onClick={onOpen}>
        {pending ? <LoaderCircleIcon className="animate-spin" /> : <GitPullRequestIcon />} Open PR
      </Button>
    </div>
  )
}

function Inbox({ view }: { view: KnowledgeView }) {
  const { update, approve, reject, openPr } = useKnowledgeActions()
  const groups = useMemo(() => groupItems(view.items), [view.items])
  const [tab, setTab] = useState<InboxTab>('pending')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [editingId, setEditingId] = useState<string | null>(null)

  const list = groups[tab]
  const selected = list.find((i) => i.id === selectedId) ?? list[0] ?? null
  const index = selected ? list.indexOf(selected) : -1

  // scroll only when the keyboard moved the selection: a click selects too (mousedown focus), and scrolling then would
  // move the card under the pointer before mouseup, so the click on Approve/Reject would be lost
  const scrollNext = useRef(false)
  useEffect(() => {
    if (!scrollNext.current || !selected) return
    scrollNext.current = false
    document.getElementById(`item-${selected.id}`)?.scrollIntoView?.({ block: 'nearest' })
  }, [selected?.id]) // eslint-disable-line react-hooks/exhaustive-deps

  const move = (d: number) => {
    if (!list.length) return
    scrollNext.current = true
    setSelectedId(list[Math.min(list.length - 1, Math.max(0, index + d))].id)
  }
  const neighbour = (id: string) => {
    const i = list.findIndex((x) => x.id === id)
    return list[i + 1]?.id ?? list[i - 1]?.id ?? null
  }
  const doApprove = (item: KnowledgeItem) => {
    if (!isDecidable(item) || editingId === item.id) return
    setSelectedId(neighbour(item.id))
    approve.mutate(item)
  }
  const doReject = (item: KnowledgeItem) => {
    if (!isRejectable(item) || editingId === item.id) return
    setSelectedId(neighbour(item.id))
    reject.mutate(item)
  }

  useInboxKeys({
    next: () => move(1),
    prev: () => move(-1),
    approve: () => { if (selected) { scrollNext.current = true; doApprove(selected) } },
    reject: () => { if (selected) { scrollNext.current = true; doReject(selected) } },
    edit: () => selected && isEditable(selected) && setEditingId(selected.id),
  }, !editingId)

  const tabs: { value: InboxTab; label: string; count: number }[] = [
    { value: 'pending', label: 'Pending', count: groups.pending.length },
    { value: 'claude_md', label: 'For CLAUDE.md', count: groups.claude_md.length },
    { value: 'history', label: 'History', count: 0 },
  ]

  return (
    <section aria-labelledby="inbox-title" data-testid="knowledge-inbox">
      <div className="mb-3 flex flex-wrap items-end gap-x-3 gap-y-1">
        <div className="min-w-0 flex-1">
          <h2 id="inbox-title" className="text-base font-semibold tracking-tight">Inbox</h2>
          <p className="mt-0.5 text-sm text-muted-foreground">What agents learned. Nothing is saved until you approve it.</p>
        </div>
        <p className="hidden items-center gap-1.5 text-xs text-muted-foreground lg:flex" aria-hidden>
          <Kbd>J</Kbd><Kbd>K</Kbd> move <Kbd>A</Kbd> approve <Kbd>X</Kbd> reject <Kbd>E</Kbd> edit
        </p>
      </div>
      <Tabs value={tab} onValueChange={(v) => { setTab(v as InboxTab); setSelectedId(null); setEditingId(null) }} className="gap-3">
        <TabsList aria-label="Inbox" className="h-9 w-full sm:w-fit">
          {tabs.map((t) => (
            <TabsTrigger key={t.value} value={t.value} data-testid={`tab-${t.value}`} className="min-h-8 px-3">
              {t.label}
              {t.count > 0 && (
                <span data-testid={`tab-count-${t.value}`} className="inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-foreground/10 px-1 text-[10px] font-semibold tabular-nums">{t.count}</span>
              )}
            </TabsTrigger>
          ))}
        </TabsList>
        {tabs.map((t) => (
          <TabsContent key={t.value} value={t.value} className="space-y-3">
            {t.value === 'claude_md' && (
              <PrBar view={view} items={groups.claude_md} pending={openPr.isPending} onOpen={() => openPr.mutate()} />
            )}
            {groups[t.value].length === 0 ? (
              <EmptyTab tab={t.value} />
            ) : (
              <ul className="space-y-3" aria-label={t.label}>
                {groups[t.value].map((item) => (
                  <li key={item.id}>
                    <ItemCard
                      item={item}
                      view={view}
                      selected={selected?.id === item.id}
                      editing={editingId === item.id}
                      busy={(approve.isPending && approve.variables?.id === item.id) || (reject.isPending && reject.variables?.id === item.id)}
                      onSelect={() => setSelectedId(item.id)}
                      onEditing={(on) => setEditingId(on ? item.id : null)}
                      onUpdate={(patch) => update.mutate({ id: item.id, patch })}
                      onApprove={() => doApprove(item)}
                      onReject={() => doReject(item)}
                    />
                  </li>
                ))}
              </ul>
            )}
          </TabsContent>
        ))}
      </Tabs>
      <p data-testid="memory-note" className="mt-5 text-xs leading-relaxed text-muted-foreground">
        Memory notes are private to you, saved in <code className="break-all font-mono">{view.memory_dir}</code>. mifal only adds notes there and never edits or deletes yours.
      </p>
    </section>
  )
}

export default function KnowledgePage() {
  const q = useKnowledge()
  return (
    <div className="min-h-dvh">
      <SiteHeader />
      <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6 sm:py-10">
        <PageHeader title="Knowledge" description="How this repo runs, and what agents have learned about working in it." />
        <div className={cn('grid gap-8 md:gap-10')}>
          <ProfileCard />
          {q.isPending ? (
            <InboxSkeleton />
          ) : q.isError ? (
            <LoadError title="Couldn’t load the inbox" error={q.error as Error} onRetry={() => void q.refetch()} retrying={q.isFetching} testId="knowledge-error" />
          ) : (
            <Inbox view={q.data} />
          )}
        </div>
      </main>
    </div>
  )
}
