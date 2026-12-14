import { Hint } from '@/components/hint'
import { ArrowDownIcon, ArrowUpIcon, ChevronDownIcon, ChevronRightIcon, GripVerticalIcon } from 'lucide-react'
import { Fragment, useMemo, useState } from 'react'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { LoadError } from '@/features/settings/layout'
import { useIsMobile } from '@/hooks/use-mobile'
import { useRepos } from '@/lib/repo'
import { SKILL_CHAT_TYPES, type Skill, type SkillChatType, type SkillExtraTool, type SkillRuleEntry } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { EnableReviewDialog } from './EnableReviewDialog'
import { useApproveSkill, usePutSkillRules, useReorderSkills, useSkillRules, useSkills } from './hooks'
import { type CellValue, needsReview, type Place, withRule } from './resolve'
import { RuleControl } from './RuleControl'
import { SkillIcon } from './SkillIcon'

const ALL = '__all__'
const CHAT_LABEL: Record<SkillChatType, string> = { run: 'Run', ticket: 'Ticket', workflow: 'Workflow', telegram: 'Telegram', followups: 'Follow-ups' }

interface Column { key: string; label: string; place: Place; repo: string | null; repoName: string | null; child: boolean }
interface Pending { skill: Skill; place: Place }

/** skills sorted the way the resolver does: priority first */
function byPriority(skills: Skill[]): Skill[] {
  return [...skills].sort((a, b) => b.priority - a.priority || a.label.localeCompare(b.label) || a.id.localeCompare(b.id))
}

export function WhereActiveTab({ initialRepo }: { initialRepo?: string | null }) {
  const skillsQ = useSkills()
  const rulesQ = useSkillRules()
  const reposQ = useRepos()
  const put = usePutSkillRules()
  const approve = useApproveSkill()
  const reorder = useReorderSkills()
  const isMobile = useIsMobile()
  const [repoFilter, setRepoFilter] = useState<string>(initialRepo || ALL)
  const [chatFilter, setChatFilter] = useState<string>(ALL)
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set(initialRepo ? [initialRepo] : []))
  const [pending, setPending] = useState<Pending | null>(null)
  const [dragId, setDragId] = useState<string | null>(null)

  const skills = useMemo(() => byPriority(skillsQ.data ?? []), [skillsQ.data])
  const rules: SkillRuleEntry[] = rulesQ.data ?? []
  const repos = reposQ.data?.repos ?? []
  const shownRepos = repoFilter === ALL ? repos : repos.filter((r) => r.id === repoFilter)

  const columns = useMemo<Column[]>(() => {
    const cols: Column[] = [{ key: 'global', label: 'Global', place: { repo: null, chat: null }, repo: null, repoName: null, child: false }]
    for (const r of shownRepos) {
      cols.push({ key: `repo:${r.id}`, label: r.name, place: { repo: r.id, chat: null }, repo: r.id, repoName: r.name, child: false })
      if (expanded.has(r.id) || chatFilter !== ALL) {
        for (const c of SKILL_CHAT_TYPES) {
          if (chatFilter !== ALL && chatFilter !== c) continue
          cols.push({ key: `chat:${r.id}:${c}`, label: CHAT_LABEL[c], place: { repo: r.id, chat: c }, repo: r.id, repoName: r.name, child: true })
        }
      }
    }
    return cols
  }, [shownRepos, expanded, chatFilter])

  const isOpen = (id: string) => expanded.has(id) || chatFilter !== ALL
  const toggleRepo = (id: string) => setExpanded((cur) => {
    const next = new Set(cur)
    if (!next.delete(id)) next.add(id)
    return next
  })

  const apply = (skill: Skill, place: Place, value: CellValue) => put.mutate({ id: skill.id, rules: withRule(rules, skill.id, place, value) })
  const change = (skill: Skill, place: Place, value: CellValue) => {
    if (value === 'on' && needsReview(skill)) setPending({ skill, place })
    else apply(skill, place, value)
  }
  const approveAndApply = (tools: SkillExtraTool[]) => {
    if (!pending) return
    const { skill, place } = pending
    approve.mutate({ id: skill.id, body: { allowed_tools: tools, version: skill.current_version } }, {
      onSuccess: () => { setPending(null); apply(skill, place, 'on') },
    })
  }

  const move = (id: string, to: number) => {
    const from = skills.findIndex((s) => s.id === id)
    if (from < 0 || to < 0 || to >= skills.length || from === to) return
    const order = skills.map((s) => s.id)
    order.splice(to, 0, order.splice(from, 1)[0])
    const priority = new Map(order.map((sid, i) => [sid, order.length - i]))
    const changes = skills.filter((s) => priority.get(s.id) !== s.priority).map((s) => ({ id: s.id, priority: priority.get(s.id)! }))
    if (changes.length) reorder.mutate(changes)
  }

  if (skillsQ.isError || rulesQ.isError) {
    const q = skillsQ.isError ? skillsQ : rulesQ
    return <LoadError title="Could not load the skill rules" error={q.error} onRetry={() => { void skillsQ.refetch(); void rulesQ.refetch() }} retrying={q.isFetching} />
  }
  if (skillsQ.isPending || rulesQ.isPending) {
    return <div className="space-y-2" aria-busy="true" aria-label="Loading rules">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-16 w-full rounded-xl" />)}</div>
  }

  const repoItems = [{ value: ALL, label: 'All repos' }, ...repos.map((r) => ({ value: r.id, label: r.name }))]
  const chatItems = [{ value: ALL, label: 'All chat types' }, ...SKILL_CHAT_TYPES.map((c) => ({ value: c, label: CHAT_LABEL[c] }))]
  const busy = put.isPending || reorder.isPending

  const filters = (
    <div className="mb-4 flex flex-col gap-2 sm:flex-row" data-testid="skill-filters">
      <Select value={repoFilter} items={repoItems} onValueChange={(v) => setRepoFilter(v as string)}>
        <SelectTrigger aria-label="Filter by repo" data-testid="filter-repo" className="h-11 w-full sm:h-9 sm:w-48"><SelectValue /></SelectTrigger>
        <SelectContent alignItemWithTrigger={false}>
          {repoItems.map((i) => <SelectItem key={i.value} value={i.value} className="min-h-11 md:min-h-0">{i.label}</SelectItem>)}
        </SelectContent>
      </Select>
      <Select value={chatFilter} items={chatItems} onValueChange={(v) => setChatFilter(v as string)}>
        <SelectTrigger aria-label="Filter by chat type" data-testid="filter-chat" className="h-11 w-full sm:h-9 sm:w-48"><SelectValue /></SelectTrigger>
        <SelectContent alignItemWithTrigger={false}>
          {chatItems.map((i) => <SelectItem key={i.value} value={i.value} className="min-h-11 md:min-h-0">{i.label}</SelectItem>)}
        </SelectContent>
      </Select>
    </div>
  )

  const moveButtons = (s: Skill, i: number) => (
    <span className="inline-flex shrink-0 items-center gap-0.5">
      <button type="button" aria-label={`Move ${s.label} up`} data-testid="skill-up" disabled={i === 0 || busy} onClick={() => move(s.id, i - 1)}
        className="grid size-8 place-items-center rounded-md text-muted-foreground hover:bg-muted disabled:opacity-30 max-md:size-11"><ArrowUpIcon className="size-4" /></button>
      <button type="button" aria-label={`Move ${s.label} down`} data-testid="skill-down" disabled={i === skills.length - 1 || busy} onClick={() => move(s.id, i + 1)}
        className="grid size-8 place-items-center rounded-md text-muted-foreground hover:bg-muted disabled:opacity-30 max-md:size-11"><ArrowDownIcon className="size-4" /></button>
    </span>
  )

  const colLabel = (c: Column) => (c.place.chat ? `${CHAT_LABEL[c.place.chat]} chats in ${c.repoName}` : c.place.repo ? `Repo ${c.label}` : 'Everywhere')

  return (
    <div data-testid="where-active">
      <p className="mb-4 text-sm text-muted-foreground">
        Turn each skill on or off everywhere, in a repo, or in one chat type of a repo. The most specific rule wins: chat type, then repo, then global. No rule means off.
      </p>
      {filters}
      {shownRepos.length === 0 && (
        <p className="mb-3 text-sm text-muted-foreground" data-testid="no-repos">
          {repoFilter !== ALL ? 'Repo not found.' : 'Register a repo to set per-repo rules.'}
        </p>
      )}
      {isMobile ? (
        <ul className="space-y-3" data-testid="skill-rule-list">
          {skills.map((s, i) => (
            <li key={s.id} data-testid="skill-rule-card" className="rounded-xl border bg-card p-3">
              <div className="mb-2 flex items-center gap-2">
                <SkillIcon name={s.icon} className="size-5 shrink-0" />
                <Hint text={s.label} className="min-w-0 flex-1"><span className="min-w-0 flex-1 truncate font-medium">{s.label}</span></Hint>
                {moveButtons(s, i)}
              </div>
              <div className="space-y-2">
                {columns.map((c) => (
                  <div key={c.key} className={cn('flex flex-col gap-1 rounded-lg bg-muted/40 p-2', c.child && 'ml-4')}>
                    <span className="flex items-center gap-1 text-sm font-medium">
                      {!c.child && c.repo && (
                        <button type="button" aria-label={`${isOpen(c.repo) ? 'Hide' : 'Show'} chat types of ${c.label}`} aria-expanded={isOpen(c.repo)}
                          onClick={() => toggleRepo(c.repo!)} className="grid size-11 place-items-center rounded-md -ml-2">
                          {isOpen(c.repo) ?<ChevronDownIcon className="size-4" /> : <ChevronRightIcon className="size-4" />}
                        </button>
                      )}
                      {c.label}
                    </span>
                    <RuleControl skillId={s.id} place={c.place} rules={rules} label={`${s.label}: ${colLabel(c)}`} disabled={busy} onChange={(v) => change(s, c.place, v)} />
                  </div>
                ))}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <div className="overflow-x-auto rounded-xl border" data-testid="skill-matrix">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b bg-muted/40 text-left">
                <th scope="col" className="sticky left-0 z-10 min-w-48 bg-muted px-3 py-2 font-medium">Skill</th>
                {columns.map((c) => (
                  <th key={c.key} scope="col" className={cn('max-w-48 px-3 py-2 font-medium', c.child && 'bg-muted/60 text-muted-foreground')}><Hint text={c.label}>
                    <span className="flex items-center gap-1">
                      {!c.child && c.repo && (
                        <button type="button" aria-label={`${isOpen(c.repo) ? 'Hide' : 'Show'} chat types of ${c.label}`} aria-expanded={isOpen(c.repo)}
                          onClick={() => toggleRepo(c.repo!)} className="grid size-6 shrink-0 place-items-center rounded hover:bg-muted">
                          {isOpen(c.repo) ?<ChevronDownIcon className="size-4" /> : <ChevronRightIcon className="size-4" />}
                        </button>
                      )}
                      <span className="min-w-0 truncate">{c.label}</span>
                    </span>
                  </Hint></th>
                ))}
              </tr>
            </thead>
            <tbody>
              {skills.map((s, i) => (
                <Fragment key={s.id}>
                  <tr
                    data-testid="skill-rule-row"
                    draggable
                    onDragStart={() => setDragId(s.id)}
                    onDragOver={(e) => { if (dragId) e.preventDefault() }}
                    onDrop={(e) => { e.preventDefault(); if (dragId) move(dragId, i); setDragId(null) }}
                    onDragEnd={() => setDragId(null)}
                    className={cn('border-b last:border-0', dragId === s.id && 'opacity-50')}
                  >
                    <th scope="row" className="sticky left-0 z-10 bg-card px-3 py-2 text-left font-normal">
                      <span className="flex items-center gap-2">
                        <GripVerticalIcon aria-hidden className="size-4 shrink-0 cursor-grab text-muted-foreground" />
                        <SkillIcon name={s.icon} className="size-4 shrink-0" />
                        <Hint text={s.label} className="min-w-0 flex-1"><span className="min-w-0 flex-1 truncate font-medium">{s.label}</span></Hint>
                        {moveButtons(s, i)}
                      </span>
                    </th>
                    {columns.map((c) => (
                      <td key={c.key} className={cn('px-3 py-2', c.child && 'bg-muted/20')}>
                        <RuleControl skillId={s.id} place={c.place} rules={rules} label={`${s.label}: ${colLabel(c)}`} disabled={busy} onChange={(v) => change(s, c.place, v)} />
                      </td>
                    ))}
                  </tr>
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <EnableReviewDialog skill={pending?.skill ?? null} busy={approve.isPending} onCancel={() => setPending(null)} onApprove={approveAndApply} />
    </div>
  )
}
