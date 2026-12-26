// #1501: the Finish window has a way out for every blocker the finish gate can return, and an old design with `Coder decides`
// on a dialog question shows that question with a field.
import { readFileSync } from 'node:fs'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { api } from '@/lib/api/client'
import type { FinishGate, GateBlockerKind } from '@/lib/api/types'
import { GATE_FIXES } from './gateFixes'
import { FinishPopup } from './FinishPopup'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getBrief: vi.fn(), saveAnswers: vi.fn(), getScreens: vi.fn(), getFinishGate: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: Object.assign(vi.fn(), { success: vi.fn(), error: vi.fn(), info: vi.fn() }) }))
vi.mock('./FinishDialog', () => ({ FinishDialog: () => null }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

function popup(gate: FinishGate, openQuestions = 0, onGo = vi.fn()) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })}>
      <MemoryRouter initialEntries={['/r/test']}><Routes><Route path="/r/:repo" element={
        <FinishPopup open onOpenChange={() => {}} number={9} option="a" version="v1" gate={gate} screens={{ version: 'v1', screens: [] }} pins={[]}
          state={{ briefApproved: true, openQuestions, busy: false }} onGo={onGo} onDone={() => {}} />
      } /></Routes></MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  m.getBrief.mockResolvedValue({ markdown: '', has_ui: true, approved: true, comment_url: null, demos_exist: true })
})

describe('the kinds of blocker', () => {
  it('are the ones the server returns (the API contract lists them)', () => {
    const yaml = readFileSync('../docs/api/1501-designer-answers/openapi.yaml', 'utf8')
    const listed = /enum: \[(not_built[^\]]*)\]/.exec(yaml)?.[1].split(',').map((k) => k.trim()) ?? []
    expect(Object.keys(GATE_FIXES).sort()).toEqual([...listed].sort())
  })

  it.each(Object.keys(GATE_FIXES) as GateBlockerKind[])('%s has a fix or a button in the Finish window', async (kind) => {
    const onGo = vi.fn()
    popup({ can_finish: false, review_version: null, blockers: [`blocked: ${kind}`], items: [{ kind, message: `blocked: ${kind}` }] }, 0, onGo)
    const row = await screen.findByTestId(`fix-${kind}`)
    expect(row).toHaveTextContent(`blocked: ${kind}`)
    const button = within(row).getByRole('button')
    await userEvent.click(button)
    expect(onGo).toHaveBeenCalledWith(GATE_FIXES[kind].target)
  })
})

describe('an old Coder decides on a dialog question', () => {
  const q = 'Delete: undo or a confirm dialog, and for which kinds of item?'
  const markdown = `# T\n\n## Open questions\n- ${q}\n\n## Answers\n- ${q} → Coder decides\n`

  it('shows the question with a field and the designer’s answer as a suggestion', async () => {
    m.getBrief.mockResolvedValue({
      markdown, has_ui: true, approved: true, comment_url: null, demos_exist: true, surface_questions: [q],
      designer_answers: { [q]: 'Undo for a card, a dialog for a whole list.' },
    })
    m.saveAnswers.mockResolvedValue({ markdown })
    popup({ can_finish: false, review_version: null, blockers: ['x'], items: [{ kind: 'surface', message: 'x' }] }, 1)
    const field = await screen.findByTestId('question-answer-0')
    expect(field).toHaveValue('Undo for a card, a dialog for a whole list.')
    expect(screen.getByTestId('question-badge-0')).toHaveTextContent('Needs your answer')
    expect(screen.getByTestId('question-coder-0')).toBeDisabled()
    await userEvent.clear(field)
    await userEvent.type(field, 'A dialog for every delete.')
    await userEvent.click(screen.getByTestId('question-save-0'))
    expect(m.saveAnswers.mock.calls[0][2].answers[0]).toMatchObject({ question: q, answer: 'A dialog for every delete.', coder_decides: false })
  })
})

describe('the designer’s answer', () => {
  const q = 'Which colour?'
  it('shows as the designer’s, prefilled, and a change is saved as a plain answer for the server to mark', async () => {
    m.getBrief.mockResolvedValue({
      markdown: `# T\n\n## Open questions\n- ${q}\n\n## Answers\n- ${q} → Designer decided: Green on the card.\n`, has_ui: true, approved: true,
      comment_url: null, demos_exist: true,
    })
    m.saveAnswers.mockResolvedValue({ markdown: '' })
    const { OpenQuestions } = await import('./OpenQuestions')
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={['/r/test']}><Routes><Route path="/r/:repo" element={<OpenQuestions number={9} filter="refine" id="refine-questions" />} /></Routes></MemoryRouter>
      </QueryClientProvider>,
    )
    expect(await screen.findByTestId('question-badge-0')).toHaveTextContent('Designer decided')
    const field = screen.getByTestId('question-answer-0')
    expect(field).toHaveValue('Green on the card.')
    expect(screen.getByTestId('question-save-0')).toBeDisabled()
    await userEvent.type(field, ' Red when late.')
    await userEvent.click(screen.getByTestId('question-save-0'))
    expect(m.saveAnswers.mock.calls[0][2].answers[0]).toMatchObject({ answer: 'Green on the card. Red when late.', coder_decides: false, designer_decides: false })
  })
})
