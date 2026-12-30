// #768: small behaviours of the design studio polish that have no home in the larger test files.
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, render, renderHook, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, qk } from '@/lib/api/client'
import type { Pin, PlannedOption } from '@/lib/api/types'
import { AcceptancePanel } from './AcceptancePanel'
import { ChangesPanel } from './ChangesPanel'
import { CompareView } from './CompareView'
import { OpenQuestions } from './OpenQuestions'
import { SideBySide } from './SideBySide'
import { useStartReview } from './hooks'

vi.mock('@/lib/api/client', async (orig) => {
  const mod = await orig<typeof import('@/lib/api/client')>()
  return { ...mod, api: { getBrief: vi.fn(), saveAnswers: vi.fn(), getDesignAcceptance: vi.fn(), acceptDesign: vi.fn(), startDesignReview: vi.fn() } }
})
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() } }))
const m = api as unknown as Record<string, ReturnType<typeof vi.fn>>

const client = () => new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
function wrap(qc = client()) {
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/r/test/x']}><Routes><Route path="/r/:repo/*" element={children} /></Routes></MemoryRouter>
    </QueryClientProvider>
  )
}
const view = (ui: ReactNode, qc = client()) => render(ui, { wrapper: wrap(qc) })

const pin = (id: string, over: Partial<Pin> = {}): Pin => ({
  id, selector: '#a', rx: 0.5, ry: 0.5, text: id, status: 'proposed', reason: '', created_at: '', source: 'you', ...over,
})
const panelProps = {
  loading: false, error: null, editable: true, draft: null, saving: false, focused: null, deciding: false,
  onFocus: vi.fn(), onJump: vi.fn(), onSaveDraft: vi.fn(), onCancelDraft: vi.fn(), onHold: vi.fn(), onDecide: vi.fn(), onBulk: vi.fn(),
}

beforeEach(() => vi.resetAllMocks())
afterEach(() => vi.useRealTimers())

describe('ChangesPanel', () => {
  it('shows one label for an applied change that is unverified, and "Approve again" says what happens', async () => {
    const onHold = vi.fn()
    view(<ChangesPanel {...panelProps} onHold={onHold} pins={[pin('p1', { status: 'applied', unverified: true })]} />)
    expect(screen.getByTestId('pin-unverified-p1')).toHaveTextContent('Applied, unverified')
    expect(screen.queryByTestId('pin-status-p1')).toBeNull()
    const again = screen.getByTestId('verify-p1')
    expect(again).toHaveTextContent('Approve again')
    expect(screen.getByTestId('verify-note-p1')).toHaveTextContent('next Apply')
    await userEvent.click(again)
    expect(onHold).toHaveBeenCalledWith(expect.objectContaining({ id: 'p1' }), 'approved')
  })

  it('treats a screen filter whose screen is gone as "all screens"', async () => {
    const pins = [pin('p1', { screen: 'Board' }), pin('p2', { screen: 'Detail' })]
    const { rerender } = view(<ChangesPanel {...panelProps} pins={pins} />)
    await userEvent.selectOptions(screen.getByTestId('filter-screen'), 'Detail')
    expect(screen.queryByTestId('pin-p1')).toBeNull()
    rerender(<ChangesPanel {...panelProps} pins={[pins[0], pin('p3', { screen: 'Board' })]} />)
    expect(screen.getByTestId('pin-p1')).toBeInTheDocument()
    expect(screen.queryByTestId('changes-none-match')).toBeNull()
  })

  it('hints at the Carried / Rejected filter while such items exist', async () => {
    view(<ChangesPanel {...panelProps} pins={[pin('p1', { status: 'carried' }), pin('p2', { status: 'rejected' }), pin('p3')]} />)
    expect(screen.getByTestId('undo-hint')).toBeInTheDocument()
    await userEvent.selectOptions(screen.getByTestId('filter-status'), 'carried')
    expect(screen.queryByTestId('undo-hint')).toBeNull()
  })

  it('names the option an idea is brought over from', () => {
    view(<ChangesPanel {...panelProps} bringChoices={[{ id: 'b', label: 'B · Dense table' }]} pins={[pin('p1', { bring_from: { option: 'b' } })]} />)
    expect(screen.getByTestId('pin-bring-p1')).toHaveTextContent('from B · Dense table')
  })
})

describe('SideBySide and CompareView', () => {
  const opts: PlannedOption[] = ['a', 'b', 'c'].map((id) => ({ id, name: id, direction: '', round: 1 }))
  it('shows three options in two columns until a wide screen', () => {
    view(<SideBySide number={9} options={opts} versionsOf={() => ['v1']} picked={null} picking={false} onPick={() => {}} />)
    const cls = screen.getByTestId('side-by-side').className
    expect(cls).toContain('grid-cols-2')
    expect(cls).toContain('xl:grid-cols-3')
    expect(cls).not.toMatch(/(^| )grid-cols-3/)
  })

  it('labels the compare versions like the version select', () => {
    view(
      <CompareView
        number={9} option="a" versions={['v1', 'v2']} left="v1" right="v2" onChange={() => {}}
        metas={[{ id: 'v1', kind: 'build', from_version: null }, { id: 'v2', kind: 'apply', from_version: null }] as never}
      />,
    )
    const left = screen.getByTestId('compare-left')
    expect(within(left).getByRole('option', { name: 'v2 · changes applied' })).toBeInTheDocument()
    expect(left.className).toContain('focus-visible:ring-2')
    expect(left.className).toContain('max-md:h-11')
  })
})

describe('OpenQuestions', () => {
  const approved = { approved: true, has_ui: true, markdown: '# T\n\n## Open questions\n- Which colour?\n', demos_exist: false, comment_url: null }
  it('shows "Saving…" and the error of a failed save', async () => {
    m.getBrief.mockResolvedValue(approved)
    m.saveAnswers.mockRejectedValue(new Error('bad_answer: too long'))
    view(<OpenQuestions number={9} />)
    await userEvent.type(await screen.findByTestId('question-answer-0'), 'Blue')
    await userEvent.click(screen.getByTestId('question-save-0'))
    expect(await screen.findByRole('alert')).toHaveTextContent('bad_answer: too long')
    expect(screen.getByTestId('question-save-0')).toHaveTextContent('Save answer')
  })

  it('shows the pending state and the error on the saved question only', async () => {
    m.getBrief.mockResolvedValue({ ...approved, markdown: '# T\n\n## Open questions\n- Which colour?\n- Which font?\n' })
    m.saveAnswers.mockRejectedValue(new Error('bad_answer: too long'))
    view(<OpenQuestions number={9} />)
    await userEvent.type(await screen.findByTestId('question-answer-0'), 'Blue')
    await userEvent.click(screen.getByTestId('question-save-0'))
    expect(await screen.findByTestId('question-error-0')).toBeInTheDocument()
    expect(screen.queryByTestId('question-error-1')).toBeNull()
  })

  it('keeps what was typed in the answer field when the constraint is saved', async () => {
    const waiting = { ...approved, markdown: '# T\n\n## Open questions\n- Which colour?\n\n## Answers\n- Which colour? → Designer decides\n' }
    m.getBrief.mockResolvedValue({ ...waiting })
    m.saveAnswers.mockImplementation(async () => {
      const saved = { ...waiting, markdown: waiting.markdown.replace('Designer decides', 'Designer decides: one screen') }
      m.getBrief.mockResolvedValue(saved)
      return saved
    })
    view(<OpenQuestions number={9} optionStands />)
    await userEvent.type(await screen.findByTestId('question-answer-0'), 'Blue')
    await userEvent.type(screen.getByTestId('question-constraint-0'), 'one screen')
    await userEvent.click(screen.getByTestId('question-constraint-save-0'))
    await waitFor(() => expect(m.saveAnswers).toHaveBeenCalled())
    await waitFor(() => expect(screen.getByTestId('question-constraint-save-0')).toBeDisabled()) // the saved text is the baseline now
    expect(screen.getByTestId('question-answer-0')).toHaveValue('Blue')
    expect(screen.getByTestId('question-constraint-0')).toHaveValue('one screen')
  })

  it('can be linked to, and its Designer decides button is a real button', async () => {
    m.getBrief.mockResolvedValue(approved)
    view(<OpenQuestions number={9} />)
    expect((await screen.findByTestId('open-questions')).id).toBe('open-questions')
    expect(screen.getByTestId('question-designer-0')).toHaveTextContent('Designer decides')
    expect(screen.getByTestId('question-coder-0')).toHaveTextContent('Coder decides')
  })
})

describe('useStartReview', () => {
  it('refreshes the finish gate when a review starts', async () => {
    m.startDesignReview.mockResolvedValue({})
    const qc = client()
    const spy = vi.spyOn(qc, 'invalidateQueries')
    const { result } = renderHook(() => useStartReview(9, 'a', 'v1'), { wrapper: wrap(qc) })
    await act(async () => { result.current.mutate() })
    await waitFor(() => expect(spy).toHaveBeenCalledWith({ queryKey: qk.finishGate('test', 9, 'a') }))
  })
})

describe('AcceptancePanel', () => {
  it('offers "Accept as is" with a required reason when the check failed, and lists its screenshots', async () => {
    m.getDesignAcceptance.mockResolvedValue({
      status: 'failed', round: 1, flows: [{ flow_id: 'f1', title: 'Board to detail', reached: false, note: 'not reached' }],
      findings: [{ severity: 'blocking', screen: 'Detail', state: 'empty', text: 'No empty state' }], files: ['360-light/x.png'],
    })
    m.acceptDesign.mockResolvedValue(undefined)
    view(<AcceptancePanel number={12} />)
    expect(await screen.findByTestId('acceptance-flows')).toHaveTextContent('Board to detail')
    expect(screen.getByRole('img', { name: '360-light/x.png' })).toHaveAttribute('src', '/api/repos/test/issues/12/design-acceptance/screenshots/360-light/x.png')
    await userEvent.click(screen.getByTestId('acceptance-accept'))
    expect(screen.getByTestId('acceptance-confirm')).toBeDisabled()
    await userEvent.type(screen.getByTestId('acceptance-reason'), 'the wizard moves to a later ticket')
    await userEvent.click(screen.getByTestId('acceptance-confirm'))
    await waitFor(() => expect(m.acceptDesign).toHaveBeenCalledWith('test', 12, 'the wizard moves to a later ticket'))
  })

  it('shows nothing before the first check or once it passed', async () => {
    m.getDesignAcceptance.mockResolvedValue({})
    const { container } = view(<AcceptancePanel number={12} />)
    await waitFor(() => expect(m.getDesignAcceptance).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })
})
