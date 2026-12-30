import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useAutoFocus } from '@/hooks/use-mobile'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, qk } from '@/lib/api/client'
import { DisabledReason, Hint } from '@/components/hint'
import { useComposerKeys } from '@/lib/composer-keys'
import { ArrowLeftIcon, ArrowRightIcon, BotMessageSquareIcon, CheckIcon, PresentationIcon, ClockIcon, LoaderCircleIcon, PlayIcon, PlusIcon, SendIcon, SparklesIcon, SplitIcon, XIcon } from 'lucide-react'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { Segmented } from '@/features/knowledge/Segmented'
import { GrillFlow } from '@/features/grill/GrillFlow'
import { QuestionCards, lastAnswerIndex } from '@/features/skills/QuestionCards'
import { SkillBanner } from '@/features/skills/SkillBanner'
import { TldrChip } from '@/features/skills/TldrChip'
import { SkillBar } from '@/features/skills/SkillBar'
import { GRILL_SKILL_ID, isSkillRefused, loadSkill, refusedNote, skillRef, startMessage, useActiveSkills, type LoadedSkill } from '@/features/skills/hooks'
import { triageTicketPath, useRepoId } from '@/lib/repo'
import { PublishPageButton } from '@/features/publish/PublishPageButton'
import { LazyWhiteboard, type WhiteboardHandle } from '@/components/whiteboard/LazyWhiteboard'
import { MAX_B64, needsImage, summarizeBoard, type SceneElement } from '@/components/whiteboard/whiteboard-model'
import { useCreateIssue, useCreateIssues, useDraftChat, useSuggestBoard, useUpdateIssue } from '@/hooks/use-runtime'
import { useRepoBoards, useTriageSave } from '@/features/triage/useTriage'
import { NewTicketBoardStep } from './NewTicketBoardStep'
import { KickoffChoices } from './KickoffChoices'
import { developmentBoard, ensureDesignWorkflow, type KickoffChoice } from './kickoff'
import { AutonomyField } from '@/features/autonomy/AutonomyField'
import { useFeature } from '@/features/toggles/useFeature'
import { AutonomousStart, DEFAULT_LIMIT } from './AutonomousStart'
import { CreatedNotPlacedAlert, type CreatedNotPlaced } from './CreatedNotPlacedAlert'
import { createdNotPlacedOf } from '@/lib/api/created-not-placed'
import { MOD_LABEL } from '@/hooks/use-hotkey'
import { ConfirmSheet } from '@/components/confirm-sheet'
import { useCoarsePointer } from '@/features/editor/lib/hooks'
import type { ActiveSkill, Autonomy, BoardOp, BoardPayload, ChatQuestion, DraftProposal, GrillContext, PremortemMeta, PremortemRisk, SplitTask, ToggleMode } from '@/lib/api/types'
import { cn } from '@/lib/utils'
import { PremortemCards } from './PremortemCards'
import {
  applyRisks, buildBody, draftFromIssue, draftFromProposal, EMPTY_DRAFT, isDirty, MAX_TASKS, newTask, sameDraft, taskLabel, tasksFromSplit,
  wouldCycle, type TicketDraft, type TicketTask,
} from './ticket-template'

interface ChatItem {
  role: 'user' | 'assistant'
  content: string
  proposal?: DraftProposal | null
  /** the planner's suggestion to split a big task into several */
  split?: SplitTask[]
  applied?: boolean
  splitApplied?: boolean
  error?: boolean
  /** shapes the planner drew on the board with this message */
  drew?: number
  /** a skill's questions, shown as selectable cards under the latest reply */
  questions?: ChatQuestion[]
  /** the Premortem skill's risks, shown as cards, and which model and skill text made them */
  risks?: PremortemRisk[]
  riskMeta?: PremortemMeta | null
  risksApplied?: boolean
}

const MAX_TITLE = 256
const AUTONOMOUS_TOGGLE = 'mifal-1522-autonomous-umbrella'

/** An existing issue the dialog edits (the planner chat on an existing ticket). */
export interface EditableIssue { number: number; title: string; body: string }

/** What Haiku is asked about: the one ticket, or all the tasks as one text (they all go to the same board). */
function suggestionText(tasks: TicketTask[]): { title: string; body: string } {
  const first = tasks[0].draft.title.trim()
  if (tasks.length === 1) return { title: first.slice(0, MAX_TITLE), body: buildBody(tasks[0].draft).slice(0, 4000) }
  const body = tasks.map((t) => `## ${t.draft.title.trim()}\n${buildBody(t.draft)}`).join('\n\n').slice(0, 4000)
  return { title: `${first} (+${tasks.length - 1})`.slice(0, MAX_TITLE), body }
}

/**
 * The Triage page's "New ticket": a template form and a chat with the planner, then the board step (Haiku's suggestion
 * and three ways to save: start now, to the Backlog, or untriaged). With `issue` it edits that ticket instead: the form
 * starts from its current fields and one "Save changes" updates it in place.
 */
export function NewTicketDialog({
  open, onOpenChange, issue, repoControl, kickoff,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  issue?: EditableIssue
  /** a repo picker shown in the header (the Triage page covers every repo) */
  repoControl?: ReactNode
  /** the first ticket of a new project (#1023): `text` is the first message to the planner; the board step offers run / design / backlog */
  kickoff?: { text: string; name: string }
}) {
  // the "Create task" tabs: one task by default; `draft` below is the active one so the form, chat and grill work on it
  const [tasks, setTasks] = useState<TicketTask[]>(() => [newTask()])
  const [activeId, setActiveId] = useState(() => tasks[0].id)
  const [saveReport, setSaveReport] = useState<{ created: number[]; errors: string[]; umbrellaError?: string } | null>(null)
  // issue numbers an earlier partial save made, per remaining task: a retry sends them as blockers
  const [externalBlockers, setExternalBlockers] = useState<Record<string, number[]>>({})
  const [chatOpen, setChatOpen] = useState(false)
  const [pane, setPane] = useState<'form' | 'chat' | 'board'>('form') // below lg only one pane shows
  const [boardOpen, setBoardOpen] = useState(false)
  const [boardSeen, setBoardSeen] = useState(false) // once opened the board stays mounted (hidden) so the scene survives
  const [elements, setElements] = useState<readonly SceneElement[]>([])
  const [botOps, setBotOps] = useState<{ id: number; ops: BoardOp[] } | null>(null)
  const boardHandle = useRef<WhiteboardHandle | null>(null)
  const opsCount = useRef(0)
  const [items, setItems] = useState<ChatItem[]>([])
  // an active "Grill me": the text typed when it started and the draft its questions are about
  const [grill, setGrill] = useState<{ text: string; base: TicketDraft } | null>(null)
  const [confirmClose, setConfirmClose] = useState(false)
  const coarse = useCoarsePointer()
  const [boardPicked, setBoardPicked] = useState(false) // a board the person clicked, not only Haiku's suggestion
  const [confirmStart, setConfirmStart] = useState(false) // touch: "Save & start" asks first
  const [confirmTab, setConfirmTab] = useState<string | null>(null) // a filled-in tab waiting for "close this task?"
  const [toggle, setToggle] = useState<ToggleMode>('auto') // "Behind a toggle": auto = the planner decides
  const [step, setStep] = useState<'form' | 'board'>('form') // a new ticket ends with the board step
  // #1535: "Autonomous" is a second choice of this window, only while its toggle is on (not when editing, not in a kickoff)
  const autonomousOn = useFeature(AUTONOMOUS_TOGGLE) === true && !issue && !kickoff
  const [mode, setMode] = useState<'tasks' | 'autonomous'>('tasks')
  const [ticketsOpen, setTicketsOpen] = useState(false)
  const [autoGoal, setAutoGoal] = useState('')
  const [autoLimit, setAutoLimit] = useState(String(DEFAULT_LIMIT))
  const autonomousMode = autonomousOn && mode === 'autonomous'
  const [board, setBoard] = useState<string | null>(null)
  const [autonomy, setAutonomy] = useState<Autonomy | null>(null) // #622: null = the board's default
  const [choice, setChoice] = useState<KickoffChoice>('run') // kickoff: what happens to the ticket
  const [installing, setInstalling] = useState(false)
  const [kickError, setKickError] = useState<string | null>(null)
  const [sending, setSending] = useState(false) // covers the board export, before the request is pending
  const sendingRef = useRef(false)
  // the issue exists on GitHub but placing it failed: this draft is never created again (Save is gone)
  const [placed, setPlaced] = useState<CreatedNotPlaced | null>(null)
  const savingRef = useRef(false) // set at once on a click: `busy` only follows after the next render
  const qc = useQueryClient()
  const create = useCreateIssue({ inlineNotPlaced: true })
  const createMany = useCreateIssues()
  const update = useUpdateIssue()
  const chat = useDraftChat()
  const suggest = useSuggestBoard()
  const repo = useRepoId()
  const triageSave = useTriageSave(repo)
  const boards = useRepoBoards(repo)
  const skills = useActiveSkills(repo, 'ticket')
  // kickoff: Feature design is offered only when the server has a design template to install
  const designTemplates = useQuery({ queryKey: qk.workflowTemplates('design'), queryFn: () => api.listWorkflowTemplates('design'), enabled: open && !!kickoff })
  const designTemplate = designTemplates.data?.[0] ?? null
  const [skill, setSkill] = useState<LoadedSkill | null>(null)
  const editing = issue !== undefined
  const initial = useMemo(() => (issue ? draftFromIssue(issue.title, issue.body) : EMPTY_DRAFT), [issue?.number, issue?.title, issue?.body])
  const active = tasks.find((t) => t.id === activeId) ?? tasks[0]
  const draft = active.draft
  const setDraft = (d: TicketDraft) => setTasks((cur) => cur.map((t) => (t.id === active.id ? { ...t, draft: d } : t)))
  const multi = tasks.length > 1
  const titleOk = tasks.every((t) => t.draft.title.trim().length > 0)
  const busy = create.isPending || update.isPending || createMany.isPending
  const changed = editing ? !sameDraft(draft, initial) : multi || isDirty(draft)
  const hasBoard = elements.length > 0
  // blank items are dropped from the body, so only a non-blank criterion counts
  const acceptanceOk = draft.acceptance.some((a) => a.trim())
  const [acceptanceError, setAcceptanceError] = useState(false)
  const showAcceptanceError = acceptanceError && !acceptanceOk
  // bumped on every blocked save: the form focuses (and so scrolls to) the first criterion, since the Save buttons
  // sit in the fixed footer and the alert can be out of view
  const [acceptanceFocus, setAcceptanceFocus] = useState(0)

  // a fresh form every time the dialog opens
  useEffect(() => {
    if (open) {
      const first = newTask(initial)
      setTasks([first])
      setActiveId(first.id)
      setSaveReport(null)
      setExternalBlockers({})
      setPlaced(null)
      savingRef.current = false
      triageSave.reset()
      setAcceptanceError(false)
      setToggle('auto')
      setStep('form')
      setMode('tasks')
      setTicketsOpen(false)
      setAutoGoal('')
      setAutoLimit(String(DEFAULT_LIMIT))
      setBoard(null)
      setChoice('run')
      setKickError(null)
      setInstalling(false)
      setItems([])
      setGrill(null)
      setSkill(null)
      setChatOpen(editing)
      setBoardOpen(false)
      setBoardSeen(false)
      setElements([])
      setBotOps(null)
      setPane('form')
      create.reset()
      createMany.reset()
      update.reset()
      suggest.reset()
      chat.reset()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  const close = () => onOpenChange(false)
  // a typed goal is asked about on every tab: it lives in the Autonomous tab, but Escape works from any of them
  const hasGoal = autoGoal.trim() !== ''
  const requestClose = () => (hasGoal ? setConfirmClose(true) : saveReport?.umbrellaError !== undefined ? close() : (changed || hasBoard) && !busy ? setConfirmClose(true) : close())

  const selectTask = (id: string) => {
    setActiveId(id)
    setAcceptanceError(false)
  }

  const addTask = () => {
    if (tasks.length >= MAX_TASKS) return
    const t = newTask()
    setTasks((cur) => [...cur, t])
    selectTask(t.id)
    setPane('form')
  }

  // a tab with something in it asks first; an empty one closes straight away
  const requestCloseTask = (id: string) => {
    const t = tasks.find((x) => x.id === id)
    if (t && (isDirty(t.draft) || t.blockedBy.length > 0)) setConfirmTab(id)
    else closeTask(id)
  }

  const closeTask = (id: string) => {
    if (tasks.length < 2) return
    const index = tasks.findIndex((t) => t.id === id)
    const rest = tasks.filter((t) => t.id !== id).map((t) => ({ ...t, blockedBy: t.blockedBy.filter((b) => b !== id) }))
    setTasks(rest)
    if (id === active.id) selectTask(rest[Math.max(0, index - 1)].id)
  }

  const toggleBlocker = (blockerId: string) =>
    setTasks((cur) =>
      cur.map((t) => {
        if (t.id !== active.id) return t
        return { ...t, blockedBy: t.blockedBy.includes(blockerId) ? t.blockedBy.filter((b) => b !== blockerId) : [...t.blockedBy, blockerId] }
      }),
    )

  // the form's last move: check it, then ask Haiku for the board (the answer preselects it)
  const chooseBoard = () => {
    if (!titleOk || busy || placed) return
    const invalid = tasks.find((t) => !t.draft.acceptance.some((a) => a.trim()))
    if (invalid) {
      selectTask(invalid.id)
      setAcceptanceError(true)
      setPane('form') // below lg the chat pane hides the form, and with it the alert
      setAcceptanceFocus((n) => n + 1)
      return
    }
    setSaveReport(null)
    setStep('board')
    setBoard(null)
    setBoardPicked(false)
    setAutonomy(null)
    suggest.mutate(suggestionText(tasks), {
      onSuccess: (res) => { setBoard(res.suggestion?.board ?? null); setAutonomy(res.suggestion?.autonomy ?? null) },
    })
  }

  // `workflow` null = untriaged: the server makes a triage entry with a suggestion instead of putting it on a board
  const save = (start: boolean, workflow: string | null) => {
    if (!titleOk || busy || placed || savingRef.current) return
    savingRef.current = true
    // a lone retried task that still has links to tasks already created goes through the batch path, which can carry them
    if (tasks.length === 1 && !externalBlockers[tasks[0].id]?.length) {
      create.mutate(
        { title: draft.title.trim(), body: buildBody(draft), start, workflow, toggle, ...(autonomy ? { autonomy } : {}), ...(active.premortem ? { premortem: active.premortem } : {}) },
        {
          onSuccess: close,
          onError: (e) => setPlaced(createdNotPlacedOf(e)),
          onSettled: () => { savingRef.current = false },
        },
      )
      return
    }
    createMany.mutate(
      {
        tasks: tasks.map((t) => ({ key: t.id, title: t.draft.title.trim(), body: buildBody(t.draft), blocked_by: t.blockedBy, blocked_by_issues: externalBlockers[t.id] ?? [], ...(t.premortem ? { premortem: t.premortem } : {}) })),
        start, workflow, toggle, ...(autonomy ? { autonomy } : {}),
      },
      {
        onSettled: () => { savingRef.current = false },
        onSuccess: (res) => {
          const failed = res.items.filter((i) => i.number === null)
          const made = res.items.flatMap((i) => (i.number === null ? [] : [i.number]))
          if (failed.length === 0 && !res.umbrella_error) return close()
          if (failed.length === 0) {
            // every task exists, only the umbrella failed: saving again would duplicate them, so stay and say so
            setStep('form')
            setPane('form')
            setSaveReport({ created: made, errors: [], umbrellaError: res.umbrella_error ?? '' })
            return
          }
          // keep the tabs that were not created so they can be fixed and saved again
          const number = new Map(res.items.flatMap((i) => (i.number === null ? [] : [[i.key, i.number] as const])))
          const gone = new Set(number.keys())
          const rest = tasks.filter((t) => !gone.has(t.id)).map((t) => ({ ...t, blockedBy: t.blockedBy.filter((b) => !gone.has(b)) }))
          // a retry keeps the links to the tasks that were made: they go as issue numbers
          setExternalBlockers((cur) => Object.fromEntries(tasks.filter((t) => !gone.has(t.id)).map((t) => [
            t.id,
            [...new Set([...(cur[t.id] ?? []), ...t.blockedBy.flatMap((b) => (number.has(b) ? [number.get(b)!] : []))])],
          ])))
          setTasks(rest)
          setActiveId(rest[0].id)
          setStep('form')
          setPane('form') // the report sits in the form pane, which the chat pane hides below lg
          setSaveReport({
            created: made,
            errors: failed.map((i) => `${taskLabel(tasks.find((t) => t.id === i.key) ?? tasks[0], tasks.findIndex((t) => t.id === i.key))}: ${i.error ?? 'could not be created'}`),
          })
        },
      },
    )
  }

  /** kickoff's last move: run now / Backlog on the development board, or install the design workflow first and put it there */
  const saveKickoff = async () => {
    if (!titleOk || busy || installing || placed || savingRef.current) return
    setKickError(null)
    const boardsList = boards.data ?? []
    if (choice === 'design') {
      if (!designTemplate) return
      setInstalling(true)
      try {
        // the list is refetched on every try, so a retry after a half install sees the workflow that was made
        const fresh = (await qc.fetchQuery({ queryKey: qk.workflows(repo), queryFn: () => api.listWorkflows(repo), staleTime: 0 }).catch(() => null)) ?? boardsList
        const id = await ensureDesignWorkflow(repo, fresh, designTemplate)
        save(false, id)
      } catch (e) {
        setKickError(`Couldn’t add Feature design: ${e instanceof Error ? e.message : String(e)}. Nothing was saved; pick another choice or try again.`)
      } finally {
        void qc.invalidateQueries({ queryKey: qk.workflows(repo) })
        setInstalling(false)
      }
      return
    }
    const target = board ?? developmentBoard(boardsList)
    if (!target) { setKickError('This repo has no active board yet.'); return }
    save(choice === 'run', target)
  }

  const applySplit = (index: number) => {
    const split = items[index]?.split
    if (!split || split.length < 2) return
    if (tasks.length - 1 + split.length > MAX_TASKS) return
    const made = tasksFromSplit(split)
    // the active tab becomes task 1 (keeping its id, so links other tabs have to it stay); the rest are appended
    const head = made[0].id
    const rename = (id: string) => (id === head ? active.id : id)
    const fixed = made.map((t) => ({ ...t, id: rename(t.id), blockedBy: t.blockedBy.map(rename) }))
    setTasks((cur) => cur.flatMap((t) => (t.id === active.id ? fixed : [t])))
    setItems((cur) => cur.map((it, i) => (i === index ? { ...it, splitApplied: true } : it)))
    setSaveReport(null)
    setPane('form')
  }

  const retryAssign = () => {
    if (!placed?.board || triageSave.isPending) return
    triageSave.mutate({ number: placed.number, body: { board: placed.board, priority: 'normal', labels: [] } }, { onSuccess: close })
  }

  /** Save & start begins a run and cannot be undone from here: on touch it asks first, on desktop it goes straight through. */
  const requestStart = () => {
    if (!board) return
    if (coarse) setConfirmStart(true)
    else save(true, board)
  }
  const saveChanges = () => {
    if (!issue || !titleOk || !changed || busy) return
    update.mutate({ number: issue.number, title: draft.title.trim(), body: buildBody(draft), ...(active.premortem ? { premortem: active.premortem } : {}) }, { onSuccess: close })
  }

  const send = async (text: string, loaded: LoadedSkill | null = skill) => {
    const message = text.trim()
    if (!message || chat.isPending || sendingRef.current) return
    sendingRef.current = true
    setSending(true)
    const history: ChatItem[] = [...items, { role: 'user', content: message }]
    setItems(history)
    // the board goes along with every turn once it has something on it
    let board: BoardPayload | undefined
    let noPicture = false
    if (elements.length > 0) {
      board = { elements: summarizeBoard(elements) }
      if (needsImage(elements)) {
        try {
          const b64 = await boardHandle.current?.exportPng()
          if (b64 && b64.length <= MAX_B64) board.image_png_b64 = b64
          else if (b64) noPicture = true // too big for the server: the elements alone still go
        } catch {
          noPicture = true // the structured elements still go; only the picture is missing
        }
      }
    }
    if (noPicture) setItems((cur) => [...cur, { role: 'assistant', content: 'Sent without the picture of the board (freehand strokes and images): it could not be attached.', error: true }])
    sendingRef.current = false
    setSending(false)
    chat.mutate(
      {
        ...draft,
        acceptance: draft.acceptance.filter((a) => a.trim()),
        messages: history.filter((i) => !i.error).map(({ role, content }) => ({ role, content })),
        ...(board ? { board } : {}),
        ...(skillRef(loaded) ? { skill: skillRef(loaded) } : {}),
      },
      {
        onSuccess: (res) => {
          const ops = res.board_ops ?? []
          if (ops.length > 0) {
            setBotOps({ id: ++opsCount.current, ops })
            setBoardOpen(true)
            setBoardSeen(true)
          }
          if (loaded) setSkill((cur) => (cur?.id === loaded.id ? { ...cur, resume: true } : cur))
          const split = res.split && res.split.length >= 2 ? res.split : undefined
          setItems((cur) => [...cur, { role: 'assistant', content: res.reply, proposal: res.proposal, split, drew: ops.length, questions: res.questions, risks: res.risks, riskMeta: res.premortem }])
        },
        onError: (e) => {
          const refused = loaded != null && isSkillRefused(e)
          if (refused) setSkill((cur) => (cur?.id === loaded.id ? null : cur))
          setItems((cur) => [...cur, { role: 'assistant', content: refused ? refusedNote(loaded.label) : `The planner could not answer: ${e.message}`, error: true }])
        },
      },
    )
  }

  const apply = (index: number) => {
    const proposal = items[index]?.proposal
    if (!proposal) return
    setDraft(draftFromProposal(proposal))
    setItems((cur) => cur.map((it, i) => (i === index ? { ...it, applied: true } : it)))
    setPane('form')
  }

  /** Premortem: the Risks section goes to the end of the context, the risks are kept to be stored with the issue. */
  const applyPremortem = (index: number) => {
    const it = items[index]
    if (!it?.risks?.length) return
    const risks = it.risks
    const meta = it.riskMeta ?? { model: '', prompt_sha: '' }
    setTasks((cur) => cur.map((t) => (t.id === active.id ? { ...t, draft: { ...t.draft, context: applyRisks(t.draft.context, risks) }, premortem: { ...meta, risks } } : t)))
    setItems((cur) => cur.map((x, i) => (i === index ? { ...x, risksApplied: true } : x)))
    setPane('form')
  }

  const grillContext = (): GrillContext => ({
    kind: 'ticket',
    draft: {
      ...draft,
      acceptance: draft.acceptance.filter((a) => a.trim()),
      messages: [],
      ...(elements.length > 0 ? { board: { elements: summarizeBoard(elements) } } : {}),
    },
  })

  const startSkill = (s: { id: string; label: string; icon: string }, args: string) => {
    if (s.id === GRILL_SKILL_ID) { setGrill({ text: args.trim(), base: draft }); return } // keeps its structured flow
    const loaded = loadSkill(s, args)
    setSkill(loaded)
    void send(startMessage(s.label, args), loaded)
  }

  const applyGrill = (proposal: DraftProposal) => {
    setDraft(draftFromProposal(proposal))
    setItems((cur) => [...cur, { role: 'assistant', content: 'Applied the grill-me suggestions to the form.' }])
    setPane('form')
  }

  const openChat = () => {
    setChatOpen(true)
    setPane('chat')
  }

  const toggleChat = () => {
    setChatOpen((v) => !v)
    setPane('chat')
  }

  const toggleBoard = () => {
    const next = !boardOpen
    setBoardOpen(next)
    setBoardSeen(true)
    setPane(next ? 'board' : chatOpen ? 'chat' : 'form') // never leave a hidden pane selected
  }

  // a kickoff opens on the planner chat with what the person said already sent
  useEffect(() => {
    if (!open || !kickoff) return
    setChatOpen(true)
    setPane('chat')
    void send(kickoff.text)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  // the board sits beside the chat, so opening it opens the chat too (the chat is how the bot sees it)
  const showChat = chatOpen || boardOpen
  const wide = boardOpen

  return (
    <>
      <Dialog open={open} onOpenChange={(next) => (next ? onOpenChange(true) : requestClose())}>
        <DialogContent
          showCloseButton
          data-testid="new-ticket-dialog"
          className={cn(
            'flex max-h-dvh flex-col gap-0 overflow-hidden p-0 sm:max-h-[90dvh] sm:max-w-2xl',
            chatOpen && 'lg:max-w-5xl',
            wide && 'lg:max-w-7xl',
            'max-sm:top-0 max-sm:left-0 max-sm:h-dvh max-sm:max-h-none max-sm:w-screen max-sm:max-w-none max-sm:translate-x-0 max-sm:translate-y-0 max-sm:rounded-none max-sm:[--dialog-close-top:calc(0.5rem+var(--safe-top))] max-sm:[--dialog-close-right:calc(0.5rem+var(--safe-right))] max-sm:pt-(--safe-top) max-sm:pr-(--safe-right) max-sm:pb-(--safe-bottom) max-sm:pl-(--safe-left)',
          )}
          onKeyDown={(e) => {
            if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && !(e.target as HTMLElement).closest('[data-chat-input], [data-board]')) {
              e.preventDefault()
              if (autonomousMode) return // the Start form takes its own Cmd/Ctrl+Enter
              if (editing) saveChanges()
              else if (step === 'form') chooseBoard()
              else if (!placed && boardPicked) requestStart() // a suggestion alone is not a choice
            }
          }}
        >
          <DialogHeader className="gap-1 border-b p-4 pr-12 sm:p-5 sm:pr-14">
            <DialogTitle className="text-base font-semibold">{editing ? `Edit ticket #${issue.number}` : multi ? 'Create tasks' : 'Create task'}</DialogTitle>
            <DialogDescription>
              {editing
                ? 'Change the fields or ask the planner to. Nothing is saved until you press Save changes.'
                : multi
                  ? 'Each tab is one task. Saving creates them all and an umbrella issue that groups them.'
                  : 'Describe the work, or ask the planner to tighten it up. The last step picks its board.'}
            </DialogDescription>
            {step === 'form' && repoControl}
            {step === 'form' && autonomousOn && (
              <Segmented
                value={mode} onChange={setMode} label="How it runs" testId="ticket-mode" disabled={busy} className="mt-1"
                options={[{ value: 'tasks', label: 'Tasks' }, { value: 'autonomous', label: 'Autonomous' }]}
              />
            )}
          </DialogHeader>

          {autonomousMode ? (
            <AutonomousStart
              goal={autoGoal} onGoal={setAutoGoal} limit={autoLimit} onLimit={setAutoLimit} tasks={tasks} ticketsOpen={ticketsOpen} onTicketsOpen={setTicketsOpen} onCancel={requestClose}
              ticketsSlot={
                <div className="space-y-3 rounded-lg border" data-testid="auto-ticket-tabs">
                  <TaskTabs
                    tasks={tasks} activeId={active.id} disabled={busy} onSelect={selectTask} onAdd={addTask} closeLast
                    onClose={(id) => (tasks.length < 2 ? setTicketsOpen(false) : requestCloseTask(id))}
                  />
                  <div className="p-3 sm:p-4">
                    <TicketForm
                      key={active.id}
                      blockers={multi ? tasks.filter((t) => t.id !== active.id).map((t) => ({
                        id: t.id, label: taskLabel(t, tasks.indexOf(t)), checked: active.blockedBy.includes(t.id),
                        blocked: !active.blockedBy.includes(t.id) && wouldCycle(tasks, active.id, t.id),
                      })) : undefined}
                      onToggleBlocker={toggleBlocker} draft={draft} onChange={setDraft} disabled={busy} acceptanceError={false} />
                  </div>
                </div>
              }
            />
          ) : (<>

          {!editing && step === 'form' && (
            <TaskTabs
              tasks={tasks}
              activeId={active.id}
              disabled={busy}
              onSelect={selectTask}
              onAdd={addTask}
              onClose={requestCloseTask}
            />
          )}

          {showChat && step === 'form' && (
            <div role="tablist" aria-label="Pane" className="flex gap-1 border-b px-4 py-2 lg:hidden">
              {(boardOpen ? (['form', 'chat', 'board'] as const) : (['form', 'chat'] as const)).map((p) => (
                <button
                  key={p}
                  role="tab"
                  type="button"
                  aria-selected={pane === p}
                  onClick={() => setPane(p)}
                  className={cn(
                    'h-9 flex-1 rounded-md text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring',
                    pane === p ? 'bg-muted text-foreground' : 'text-muted-foreground hover:bg-muted/50',
                  )}
                >
                  {p === 'form' ? 'Ticket' : p === 'chat' ? 'Planner chat' : 'Board'}
                </button>
              ))}
            </div>
          )}

          {step === 'board' && (
            <div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-5">
              {placed && (
                <CreatedNotPlacedAlert
                  placed={placed}
                  triageTo={triageTicketPath(repo, placed.number)}
                  onLeave={close}
                  onRetry={retryAssign}
                  retrying={triageSave.isPending}
                  retryError={triageSave.isError ? triageSave.error.message : null}
                />
              )}
              {kickoff ? (
                <KickoffChoices
                  name={kickoff.name}
                  title={draft.title.trim() || tasks[0].draft.title.trim()}
                  value={choice}
                  onChange={setChoice}
                  designOffered={designTemplate !== null}
                  error={kickError}
                  disabled={busy || installing}
                />
              ) : (<>
              <NewTicketBoardStep
                suggestion={suggest.data?.suggestion ?? null}
                pending={suggest.isPending}
                error={suggest.isError ? suggest.error.message : null}
                boards={boards.data ?? []}
                boardsPending={boards.isPending}
                board={board}
                onPick={(b) => { setBoard(b); setBoardPicked(true) }}
                count={tasks.length}
              />
              {!suggest.isPending && !boards.isPending && (
                <AutonomyField
                  board={board} value={autonomy} onChange={setAutonomy}
                  suggested={suggest.data?.suggestion?.autonomy ?? null} reason={suggest.data?.suggestion?.autonomy_reason ?? ''}
                  testIdPrefix="ticket-autonomy"
                />
              )}
              </>)}
            </div>
          )}

          <div
            className={cn(
              'grid min-h-0 flex-1',
              step === 'board' && 'hidden',
              showChat && !boardOpen && 'lg:grid-cols-[minmax(0,1fr)_22rem]',
              boardOpen && 'lg:grid-cols-[minmax(0,22rem)_22rem_minmax(0,1fr)]',
            )}
          >
            <div
              role={editing ? undefined : 'tabpanel'}
              id={editing ? undefined : 'task-panel'}
              aria-labelledby={editing ? undefined : `task-tab-${active.id}`}
              className={cn('min-h-0 overflow-y-auto p-4 sm:p-5', showChat && pane !== 'form' && 'max-lg:hidden')}
            >
              {saveReport && (
                <div
                  role="alert"
                  data-testid="ticket-save-report"
                  className="mb-4 flex flex-col gap-1 rounded-md border border-status-fail/40 bg-status-fail/5 p-3 text-sm text-status-fail-text"
                >
                  <p className="break-words">
                    {saveReport.umbrellaError !== undefined
                      ? `All tasks were created (${saveReport.created.map((n) => `#${n}`).join(', ')}). The umbrella issue has a problem: ${saveReport.umbrellaError}`
                      : saveReport.created.length > 0
                        ? `Created ${saveReport.created.map((n) => `#${n}`).join(', ')}. These tasks were not created, fix them and save again. ${
                          tasks.length > 1 || externalBlockers[tasks[0]?.id]?.length
                            ? 'Saving again keeps the links to the tasks already created; its umbrella lists only the tasks saved this time.'
                            : 'A single task is saved on its own, with no links to the tasks already created or to their umbrella: add those links by hand.'
                        }`
                        : 'These tasks were not created:'}
                  </p>
                  {saveReport.umbrellaError !== undefined && (
                    <Button type="button" size="sm" variant="outline" className="self-start" onClick={close} data-testid="ticket-save-report-close">
                      Close
                    </Button>
                  )}
                  <ul className="list-disc pl-5">
                    {saveReport.errors.map((e, i) => (
                      <li key={i} className="break-words">{e}</li>
                    ))}
                  </ul>
                </div>
              )}
              <TicketForm
                key={active.id}
                blockers={multi && !editing ? tasks.filter((t) => t.id !== active.id).map((t) => ({
                  id: t.id,
                  label: taskLabel(t, tasks.indexOf(t)),
                  checked: active.blockedBy.includes(t.id),
                  blocked: !active.blockedBy.includes(t.id) && wouldCycle(tasks, active.id, t.id),
                })) : undefined}
                onToggleBlocker={toggleBlocker}
                draft={draft} onChange={setDraft} disabled={busy} acceptanceError={showAcceptanceError} focusAcceptance={acceptanceFocus} onAskChat={openChat} toggle={editing ? undefined : toggle} onToggle={setToggle} />
            </div>
            {showChat && (
              <ChatPanel
                className={cn('border-t lg:border-t-0 lg:border-l', pane !== 'chat' && 'max-lg:hidden')}
                onShowBoard={() => setPane('board')}
                items={items}
                pending={chat.isPending || sending}
                canReview={titleOk || isDirty(draft)}
                editing={editing}
                onSend={send}
                onApply={apply}
                onApplySplit={applySplit}
                onApplyRisks={applyPremortem}
                taskCount={tasks.length}
                grill={grill}
                skills={skills.data ?? []}
                skillsError={skills.isError}
                onRetrySkills={() => void skills.refetch()}
                repo={repo}
                skill={skill}
                onStartSkill={startSkill}
                onEndSkill={() => setSkill(null)}
                grillNode={grill && (
                  <GrillFlow
                    text={grill.text}
                    getContext={grillContext}
                    stale={!sameDraft(grill.base, draft)}
                    applyLabel="Approve and apply to form"
                    canApply={(res) => res.proposal_draft !== null}
                    preview={(res) => (res.proposal_draft ? <ProposalPreview proposal={res.proposal_draft} /> : null)}
                    onApply={(res) => res.proposal_draft && applyGrill(res.proposal_draft)}
                    onClose={() => setGrill(null)}
                  />
                )}
              />
            )}
            {boardSeen && (
              <section
                data-board
                aria-label="Whiteboard"
                data-testid="ticket-board"
                hidden={!boardOpen}
                className={cn(
                  'min-h-0 border-t lg:border-t-0 lg:border-l max-lg:h-[60dvh]',
                  boardOpen && pane !== 'board' && 'max-lg:hidden',
                )}
                onKeyDown={(e) => {
                  if (e.key === 'Escape') e.stopPropagation() // Escape leaves a tool, it does not close the dialog
                }}
              >
                <LazyWhiteboard onChange={setElements} botOps={botOps} handleRef={boardHandle} />
              </section>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 border-t bg-muted/30 p-3 sm:p-4" data-testid="new-ticket-footer">
            <Button
              type="button"
              variant={chatOpen ? 'secondary' : 'ghost'}
              onClick={toggleChat}
              data-testid="ticket-chat-toggle"
              aria-pressed={chatOpen}
              className={cn('max-sm:h-11', step === 'board' && 'hidden')}
            >
              <BotMessageSquareIcon /> Chat with planner
            </Button>
            <Hint text="Open a shared whiteboard to sketch with the planner" focusable={false}><Button
              type="button"
              variant={boardOpen ? 'secondary' : 'ghost'}
              onClick={toggleBoard}
              data-testid="ticket-board-toggle"
              aria-pressed={boardOpen}
              className={cn('max-sm:h-11', step === 'board' && 'hidden')}
            >
              <PresentationIcon /> Whiteboard
            </Button></Hint>
            <div className="flex-1" />
            <Button type="button" variant="ghost" onClick={requestClose} disabled={busy} className="max-sm:h-11">
              Cancel
            </Button>
            {editing ? (
              <Button
                type="button"
                onClick={saveChanges}
                disabled={!titleOk || !changed || busy}
                data-testid="ticket-save-changes"
                className="max-sm:h-11"
              >
                {busy ? <LoaderCircleIcon className="animate-spin" /> : <CheckIcon />}
                Save changes
              </Button>
            ) : step === 'form' ? (
              <Button
                type="button"
                onClick={chooseBoard}
                disabled={!titleOk || busy || saveReport?.umbrellaError !== undefined}
                data-testid="ticket-choose-board"
                className="max-sm:h-11"
              >
                Choose board <ArrowRightIcon />
              </Button>
            ) : placed ? null : kickoff ? (
              <>
                <Button type="button" variant="ghost" onClick={() => setStep('form')} disabled={busy || installing} data-testid="ticket-board-back" className="max-sm:h-11">
                  <ArrowLeftIcon /> Back
                </Button>
                <Button
                  type="button"
                  onClick={() => void saveKickoff()}
                  disabled={busy || installing || boards.isPending}
                  data-testid="kickoff-save"
                  className="max-sm:h-11"
                >
                  {busy || installing ? <LoaderCircleIcon className="animate-spin" /> : choice === 'run' ? <PlayIcon /> : null}
                  {choice === 'run' ? 'Run now' : choice === 'design' ? 'Open in Feature design' : 'Done'}
                </Button>
              </>
            ) : (
              <>
                <Button type="button" variant="ghost" onClick={() => setStep('form')} disabled={busy} data-testid="ticket-board-back" className="max-sm:h-11">
                  <ArrowLeftIcon /> Back
                </Button>
                <Hint text="Create it with no board: it waits on the Triage page with its suggestion" focusable={false}><Button
                  type="button"
                  variant="outline"
                  onClick={() => save(false, null)}
                  disabled={busy}
                  data-testid="ticket-save-untriaged"
                  className="max-sm:h-11"
                >
                  {busy && !(multi ? createMany.variables?.workflow : create.variables?.workflow) ? <LoaderCircleIcon className="animate-spin" /> : <ClockIcon />}
                  Save untriaged
                </Button></Hint>
                <Button
                  type="button"
                  variant="outline"
                  onClick={() => board && save(false, board)}
                  disabled={!board || busy}
                  aria-describedby={!board && !busy ? 'ticket-board-hint' : undefined}
                  data-testid="ticket-save-backlog"
                  className="max-sm:h-11"
                >
                  {busy && (multi ? createMany.variables?.start : create.variables?.start) === false && board ? <LoaderCircleIcon className="animate-spin" /> : null}
                  Save to Backlog
                </Button>
                <Button
                  type="button"
                  onClick={requestStart}
                  disabled={!board || busy}
                  aria-describedby={!board && !busy ? 'ticket-board-hint' : undefined}
                  data-testid="ticket-save-start"
                  className="max-sm:h-11"
                >
                  {busy && (multi ? createMany.variables?.start : create.variables?.start) === true ? <LoaderCircleIcon className="animate-spin" /> : <PlayIcon />}
                  {multi ? `Save ${tasks.length} & start` : <>Save &amp; start</>}
                </Button>
              </>
            )}
            {step === 'board' && !placed && !editing && !kickoff && !board && !busy ? (
              <p id="ticket-board-hint" data-testid="ticket-board-hint" className="w-full text-right text-xs text-muted-foreground">
                Pick a board to save, or save untriaged
              </p>
            ) : null}
            {step === 'board' && !placed && !editing && !kickoff && !coarse ? (
              <p data-testid="ticket-start-note" className="w-full text-right text-xs text-muted-foreground">
                Save &amp; start begins a run now and can’t be undone from here. Pick a board first, then <kbd className="rounded border px-1 font-sans">{MOD_LABEL}+Enter</kbd> saves and starts.
              </p>
            ) : null}
          </div>
          </>)}
        </DialogContent>
      </Dialog>

      <ConfirmSheet
        open={confirmStart}
        testId="ticket-start-confirm"
        title="Start a run now?"
        description="Starts a run now. Can’t be undone from here."
        confirmLabel={multi ? `Save ${tasks.length} & start` : 'Save & start'}
        confirmTestId="ticket-start-confirm-go"
        cancelTestId="ticket-start-confirm-cancel"
        onConfirm={() => { setConfirmStart(false); if (board) save(true, board) }}
        onCancel={() => setConfirmStart(false)}
      />

      <AlertDialog open={confirmTab !== null} onOpenChange={(o) => !o && setConfirmTab(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Close this task?</AlertDialogTitle>
            <AlertDialogDescription>What you wrote in it will be lost.</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep it</AlertDialogCancel>
            <AlertDialogAction
              data-testid="task-close-confirm"
              onClick={() => {
                if (confirmTab) closeTask(confirmTab)
                setConfirmTab(null)
              }}
            >
              Close task
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={confirmClose} onOpenChange={setConfirmClose}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{editing ? 'Discard your changes?' : multi ? 'Discard these tasks?' : 'Discard this ticket?'}</AlertDialogTitle>
            <AlertDialogDescription>{editing ? 'The ticket stays as it is.' : hasBoard ? 'The ticket and your whiteboard will be lost.' : 'What you wrote will be lost.'}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep editing</AlertDialogCancel>
            <AlertDialogAction
              data-testid="ticket-discard"
              onClick={() => {
                setConfirmClose(false)
                close()
              }}
            >
              Discard
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

interface BlockerOption { id: string; label: string; checked: boolean; blocked: boolean }

function TicketForm({
  draft, onChange, disabled, acceptanceError, focusAcceptance = 0, onAskChat, toggle, onToggle, blockers, onToggleBlocker,
}: {
  /** the other tabs this task can wait for (only with more than one tab) */
  blockers?: BlockerOption[]
  onToggleBlocker?: (id: string) => void
  draft: TicketDraft
  onChange: (d: TicketDraft) => void
  disabled: boolean
  acceptanceError: boolean
  /** changes each time a save was blocked for missing criteria: focus the first one */
  focusAcceptance?: number
  /** hidden when missing (the autonomous start has no planner chat) */
  onAskChat?: () => void
  /** "Behind a toggle" (new tickets only: undefined hides the control) */
  toggle?: ToggleMode
  onToggle?: (mode: ToggleMode) => void
}) {
  const autoFocusOk = useAutoFocus()
  const set = <K extends keyof TicketDraft>(key: K, value: TicketDraft[K]) => onChange({ ...draft, [key]: value })
  const rows = useRef<(HTMLInputElement | null)[]>([])
  const setFocusRow = (i: number) => requestAnimationFrame(() => rows.current[i]?.focus()) // after the row renders
  useEffect(() => {
    if (focusAcceptance) setFocusRow(0)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusAcceptance])

  const setItem = (i: number, value: string) => set('acceptance', draft.acceptance.map((a, j) => (j === i ? value : a)))
  const addAfter = (i: number) => {
    const next = [...draft.acceptance]
    next.splice(i + 1, 0, '')
    set('acceptance', next)
    setFocusRow(i + 1)
  }
  const remove = (i: number) => {
    const next = draft.acceptance.filter((_, j) => j !== i)
    set('acceptance', next.length ? next : [''])
    setFocusRow(Math.max(0, i - 1))
  }

  return (
    <div className="flex flex-col gap-5" data-testid="ticket-form">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="ticket-title">Title</Label>
        <Input
          id="ticket-title"
          data-testid="ticket-title"
          autoFocus={autoFocusOk}
          value={draft.title}
          maxLength={MAX_TITLE}
          disabled={disabled}
          placeholder="Short and specific: what should change?"
          onChange={(e) => set('title', e.target.value)}
          className="h-10 text-base sm:h-9 sm:text-sm"
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="ticket-summary">Summary</Label>
        <Textarea
          id="ticket-summary"
          data-testid="ticket-summary"
          value={draft.summary}
          disabled={disabled}
          placeholder="What is wrong or missing, and why does it matter?"
          onChange={(e) => set('summary', e.target.value)}
          className="min-h-24"
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="ticket-ac-0">Acceptance criteria</Label>
        <p className="text-xs text-muted-foreground">One checkable outcome per line. Press Enter for the next one.</p>
        <ul className="flex flex-col gap-1.5" data-testid="ticket-checklist">
          {draft.acceptance.map((item, i) => (
            <li key={i} className="flex items-center gap-2">
              <span aria-hidden className="size-4 shrink-0 rounded-[4px] border border-input bg-background" />
              <Input
                id={`ticket-ac-${i}`}
                ref={(el) => { rows.current[i] = el }}
                value={item}
                disabled={disabled}
                placeholder={i === 0 ? 'e.g. Users can reset their password by email' : 'Another outcome'}
                aria-label={`Acceptance criterion ${i + 1}`}
                aria-invalid={acceptanceError && i === 0 ? true : undefined}
                aria-describedby={acceptanceError && i === 0 ? 'ticket-ac-error' : undefined}
                onChange={(e) => setItem(i, e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.metaKey && !e.ctrlKey) {
                    e.preventDefault()
                    if (item.trim()) addAfter(i)
                  } else if (e.key === 'Backspace' && !item && draft.acceptance.length > 1) {
                    e.preventDefault()
                    remove(i)
                  }
                }}
                className="h-10 sm:h-8"
              />
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={`Remove criterion ${i + 1}`}
                disabled={disabled || (draft.acceptance.length === 1 && !item)}
                onClick={() => remove(i)}
                className="max-sm:size-10"
              >
                <XIcon />
              </Button>
            </li>
          ))}
        </ul>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="-ml-1 w-fit text-muted-foreground max-sm:h-10"
          disabled={disabled}
          onClick={() => addAfter(draft.acceptance.length - 1)}
        >
          <PlusIcon /> Add criterion
        </Button>
        {acceptanceError && (
          <div
            id="ticket-ac-error"
            role="alert"
            data-testid="ticket-ac-error"
            className="flex flex-col items-start gap-2 rounded-md border border-status-fail/40 bg-status-fail/5 p-3 text-sm text-status-fail-text"
          >
            <p className="break-words">
              Add at least one acceptance criterion. Not sure what to write? Ask the planner in the chat for help.
            </p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onAskChat}
              data-testid="ticket-ac-open-chat"
              className="max-sm:h-10"
            >
              <BotMessageSquareIcon /> Open planner chat
            </Button>
          </div>
        )}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="ticket-context">
          Context <span className="font-normal text-muted-foreground">(optional)</span>
        </Label>
        <Textarea
          id="ticket-context"
          data-testid="ticket-context"
          value={draft.context}
          disabled={disabled}
          placeholder="Links, constraints, repro steps, related issues"
          onChange={(e) => set('context', e.target.value)}
        />
      </div>
      {blockers && onToggleBlocker && (
        <fieldset className="flex flex-col gap-1.5" data-testid="ticket-blocked-by">
          <legend className="mb-1.5 text-sm leading-none font-medium">Blocked by</legend>
          <p className="text-xs text-muted-foreground">This task starts only after the ticked tasks are done.</p>
          {blockers.map((b) => (
            <label
              key={b.id}
              className={cn('flex min-h-11 items-center gap-2 rounded-md px-1 text-sm sm:min-h-8', b.blocked && 'text-muted-foreground')}
            >
              <input
                type="checkbox"
                checked={b.checked}
                disabled={disabled || b.blocked}
                onChange={() => onToggleBlocker(b.id)}
                className="size-4 shrink-0 accent-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
              />
              <span className="break-words">{b.label}</span>
              {b.blocked && <span className="text-xs">(would wait for each other)</span>}
            </label>
          ))}
        </fieldset>
      )}
      {toggle !== undefined && onToggle && <ToggleModeControl value={toggle} onChange={onToggle} disabled={disabled} />}
    </div>
  )
}

const TOGGLE_OPTIONS: { value: ToggleMode; label: string }[] = [
  { value: 'auto', label: 'Auto' },
  { value: 'yes', label: 'Yes' },
  { value: 'no', label: 'No' },
]

/** "Behind a toggle": Auto lets the planner decide; Yes and No override it. */
function ToggleModeControl({ value, onChange, disabled }: { value: ToggleMode; onChange: (m: ToggleMode) => void; disabled: boolean }) {
  return (
    <div className="flex flex-col gap-1.5">
      <Label id="ticket-toggle-label">Behind a toggle</Label>
      <Segmented value={value} onChange={onChange} options={TOGGLE_OPTIONS} label="Behind a toggle" disabled={disabled} testId="ticket-toggle" />
      <p className="text-xs text-muted-foreground">
        Auto lets the planner decide. Yes puts the change behind a feature toggle, created Off; turn it on in Toggles. No ships it directly to everyone.
      </p>
    </div>
  )
}

function ChatPanel({
  items, pending, canReview, editing, onSend, onApply, onApplySplit, onApplyRisks, taskCount, onShowBoard, grill, skills, skillsError, onRetrySkills, repo, skill, onStartSkill, onEndSkill, grillNode, className,
}: {
  onApplySplit: (index: number) => void
  onApplyRisks: (index: number) => void
  taskCount: number
  items: ChatItem[]
  pending: boolean
  canReview: boolean
  editing: boolean
  onSend: (text: string) => void
  onApply: (index: number) => void
  onShowBoard: () => void
  grill: unknown
  skills: ActiveSkill[]
  skillsError: boolean
  onRetrySkills: () => void
  repo: string
  skill: LoadedSkill | null
  onStartSkill: (skill: { id: string; label: string; icon: string }, args: string) => void
  onEndSkill: () => void
  grillNode: ReactNode
  className?: string
}) {
  const [text, setText] = useState('')
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => {
    end.current?.scrollIntoView?.({ block: 'end' })
  }, [items.length, pending, grill])
  const submit = () => {
    onSend(text)
    setText('')
  }
  const { onKeyDown: composerKeys } = useComposerKeys(() => submit())
  return (
    <section className={cn('flex min-h-0 flex-col bg-muted/20', className)} data-testid="ticket-chat" aria-label="Planner chat">
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4" aria-live="polite">
        {items.length === 0 && !grill && (
          <div className="flex flex-col items-start gap-3 text-sm text-muted-foreground">
            <p>
              The planner reads your {editing ? 'ticket' : 'draft'}, fixes typos, points out what is missing and suggests a cleaner version.
              You decide whether to apply it.
            </p>
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={!canReview || pending}
              onClick={() => onSend(editing ? 'Please review this ticket.' : 'Please review my draft.')}
              data-testid="ticket-chat-review"
              className="max-sm:h-10"
            >
              <SparklesIcon /> {editing ? 'Review this ticket' : 'Review my draft'}
            </Button>
          </div>
        )}
        {items.map((it, i) => (
          <div key={i} className={cn('flex flex-col gap-2', it.role === 'user' ? 'items-end' : 'items-start')}>
            <p
              className={cn(
                'max-w-[92%] rounded-xl px-3 py-2 text-sm break-words whitespace-pre-wrap',
                it.role === 'user' ? 'bg-primary text-primary-foreground' : 'bg-card ring-1 ring-border',
                it.error && 'text-status-fail-text',
              )}
            >
              {it.content}
            </p>
            {it.role === 'assistant' && !it.error && <PublishPageButton repo={repo} markdown={it.content} />}
            {it.questions && it.questions.length > 0 && i === lastAnswerIndex(items) && (
              <QuestionCards questions={it.questions} disabled={pending} onSend={onSend} />
            )}
            {Boolean(it.drew) && (
              <p className="flex items-center gap-2 text-xs text-muted-foreground" data-testid="ticket-chat-drew">
                <PresentationIcon className="size-3.5" aria-hidden /> The planner drew {it.drew} {it.drew === 1 ? 'item' : 'items'} on the board.
                <button type="button" onClick={onShowBoard} className="font-medium text-foreground underline underline-offset-2 lg:hidden">
                  View board
                </button>
              </p>
            )}
            {it.split && (
              <SplitCard split={it.split} applied={Boolean(it.splitApplied)} tooMany={taskCount - 1 + it.split.length > MAX_TASKS} onApply={() => onApplySplit(i)} />
            )}
            {it.risks && it.risks.length > 0 && <PremortemCards risks={it.risks} applied={Boolean(it.risksApplied)} onApply={() => onApplyRisks(i)} />}
            {it.proposal && <ProposalCard proposal={it.proposal} applied={Boolean(it.applied)} onApply={() => onApply(i)} />}
          </div>
        ))}
        {grillNode}
        {pending && (
          <p className="inline-flex items-center gap-2 text-sm text-muted-foreground" data-testid="ticket-chat-pending">
            <LoaderCircleIcon className="size-4 animate-spin" aria-hidden /> The planner is reading…
          </p>
        )}
        <div ref={end} />
      </div>
      <TldrChip repo={repo} chat="ticket" className="px-3 pt-1" />
      {((skills.length > 0) || skillsError || skill) && (
        <div className="space-y-2 border-t px-3 pt-2">
          {skill && <SkillBanner label={skill.label} icon={skill.icon} onEnd={onEndSkill} disabled={pending} />}
          <SkillBar skills={skills} onStart={onStartSkill} disabled={!canReview || pending || Boolean(grill)} error={skillsError} onRetry={onRetrySkills} />
          {!canReview && <p className="pb-1 text-xs text-muted-foreground" data-testid="skill-hint">Write a title or some text first to use a skill.</p>}
        </div>
      )}
      <form
        className="flex items-end gap-2 border-t p-3"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        <Textarea
          data-chat-input
          data-testid="ticket-chat-input"
          aria-label="Message the planner"
          value={text}
          rows={1}
          placeholder="Ask or answer the planner…"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={composerKeys}
          className="max-h-32 min-h-10 resize-none"
        />
        <Button type="submit" size="icon" aria-label="Send" disabled={!text.trim() || pending} className="size-10 sm:size-8">
          <SendIcon />
        </Button>
      </form>
    </section>
  )
}

/** The tab strip of "Create task": one tab per task, "+" to add one, "x" to close one (never the last). */
function TaskTabs({
  tasks, activeId, disabled, onSelect, onAdd, onClose, closeLast = false,
}: {
  /** the autonomous start: the last tab can be closed too (it closes the optional Tickets section) */
  closeLast?: boolean
  tasks: TicketTask[]
  activeId: string
  disabled: boolean
  onSelect: (id: string) => void
  onAdd: () => void
  onClose: (id: string) => void
}) {
  const many = tasks.length > 1
  const activeIndex = Math.max(0, tasks.findIndex((t) => t.id === activeId))
  const activeTask = tasks[activeIndex]
  const strip = useRef<HTMLDivElement | null>(null)
  // a tab added or picked past the visible width scrolls into view
  useEffect(() => {
    strip.current?.querySelector<HTMLElement>('[aria-selected="true"]')?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  }, [activeId, tasks.length])
  const onKeyDown = (e: React.KeyboardEvent) => {
    const to = e.key === 'ArrowRight' ? activeIndex + 1 : e.key === 'ArrowLeft' ? activeIndex - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? tasks.length - 1 : null
    if (to === null) return
    e.preventDefault()
    const next = tasks[(to + tasks.length) % tasks.length]
    onSelect(next.id)
    requestAnimationFrame(() => document.getElementById(`task-tab-${next.id}`)?.focus())
  }
  return (
    <div className="flex items-center gap-1 border-b px-4 py-2 sm:px-5" data-testid="task-tabs">
      <div ref={strip} role="tablist" aria-label="Tasks" onKeyDown={onKeyDown} className="flex min-w-0 flex-1 gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        {tasks.map((t, i) => {
          const selected = t.id === activeId
          return (
            <button
              key={t.id}
              id={`task-tab-${t.id}`}
              type="button"
              role="tab"
              aria-selected={selected}
              aria-controls="task-panel"
              tabIndex={selected ? 0 : -1}
              disabled={disabled}
              onClick={() => onSelect(t.id)}
              title={taskLabel(t, i)}
              className={cn(
                'h-11 max-w-44 shrink-0 truncate rounded-md border-b-2 px-3 text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring sm:h-9',
                selected ? 'border-primary bg-muted text-foreground' : 'border-transparent text-muted-foreground hover:bg-muted/50',
              )}
            >
              {taskLabel(t, i)}
            </button>
          )
        })}
      </div>
      {(many || closeLast) && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={`Close ${taskLabel(activeTask, activeIndex)}`}
          disabled={disabled}
          onClick={() => onClose(activeTask.id)}
          data-testid="task-close"
          className="shrink-0 max-sm:size-11"
        >
          <XIcon />
        </Button>
      )}
      <DisabledReason reason={!disabled && tasks.length >= MAX_TASKS ? `At most ${MAX_TASKS} tasks` : null}>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label="Add a task"
          disabled={disabled || tasks.length >= MAX_TASKS}
          onClick={onAdd}
          data-testid="task-add"
          className="shrink-0 max-sm:size-11"
        >
          <PlusIcon />
        </Button>
      </DisabledReason>
    </div>
  )
}

/** The planner's suggestion to split a big task: accepting makes one tab per task. */
function SplitCard({ split, applied, tooMany, onApply }: { split: SplitTask[]; applied: boolean; tooMany: boolean; onApply: () => void }) {
  return (
    <div className="w-full rounded-xl border bg-card p-3 text-sm shadow-xs" data-testid="ticket-split">
      <p className="mb-1.5 text-xs font-medium tracking-wide text-muted-foreground uppercase">Split into {split.length} tasks</p>
      <ol className="list-decimal space-y-1 pl-5">
        {split.map((t, i) => (
          <li key={i} className="break-words">
            {t.title}
            {t.blocked_by.length > 0 && (
              <span className="text-xs text-muted-foreground"> (after {t.blocked_by.map((b) => `${b + 1}`).join(', ')})</span>
            )}
          </li>
        ))}
      </ol>
      {!applied && !tooMany && (
        <p data-testid="ticket-split-replaces" id="ticket-split-replaces" className="text-xs text-muted-foreground">
          Replaces the current tab: the first task takes its place and the others become new tabs.
        </p>
      )}
      <Button
        type="button"
        size="sm"
        variant={applied ? 'secondary' : 'default'}
        disabled={applied || tooMany}
        aria-describedby={!applied && !tooMany ? 'ticket-split-replaces' : undefined}
        onClick={onApply}
        data-testid="ticket-split-apply"
        className="mt-3 max-sm:h-10"
      >
        {applied ? <CheckIcon /> : <SplitIcon />}
        {applied ? 'Tabs created' : tooMany ? `Too many tabs (${MAX_TASKS} at most)` : `Create ${split.length} tabs`}
      </Button>
    </div>
  )
}

function ProposalCard({ proposal, applied, onApply }: { proposal: DraftProposal; applied: boolean; onApply: () => void }) {
  return (
    <div className="w-full rounded-xl border bg-card p-3 text-sm shadow-xs" data-testid="ticket-proposal">
      <p className="mb-1.5 text-xs font-medium tracking-wide text-muted-foreground uppercase">Suggested edit</p>
      <ProposalPreview proposal={proposal} />
      <Button
        type="button"
        size="sm"
        variant={applied ? 'secondary' : 'default'}
        disabled={applied}
        onClick={onApply}
        data-testid="ticket-apply"
        className="mt-3 max-sm:h-10"
      >
        {applied ? <CheckIcon /> : <SparklesIcon />}
        {applied ? 'Applied' : 'Apply to form'}
      </Button>
    </div>
  )
}

function ProposalPreview({ proposal }: { proposal: DraftProposal }) {
  return (
    <div data-testid="ticket-proposal-preview">
      <p className="font-medium break-words">{proposal.title}</p>
      {proposal.summary && <p className="mt-1 break-words whitespace-pre-wrap text-muted-foreground">{proposal.summary}</p>}
      {proposal.acceptance.length > 0 && (
        <ul className="mt-2 space-y-1">
          {proposal.acceptance.map((a, i) => (
            <li key={i} className="flex items-start gap-2">
              <span aria-hidden className="mt-0.5 size-4 shrink-0 rounded-[4px] border border-input" />
              <span className="break-words">{a}</span>
            </li>
          ))}
        </ul>
      )}
      {proposal.context && <p className="mt-2 break-words whitespace-pre-wrap text-xs text-muted-foreground">{proposal.context}</p>}
    </div>
  )
}
