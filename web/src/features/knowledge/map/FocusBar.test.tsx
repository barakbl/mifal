import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { mapNote } from '../testData'
import { FocusBar } from './FocusBar'
import { NoteSheet } from './NoteSheet'

const note = mapNote({ id: 'repos/acme/widgets/gotchas/a', title: 'Port 8790 is taken', cluster: 'gotcha', health: ['stale'] })
const other = mapNote({ id: 'repos/acme/widgets/conventions/b', title: 'Tests never touch the home', cluster: 'convention' })

describe('FocusBar', () => {
  it('shows the way back (repo first in the whole-brain scope), the hops and exits', async () => {
    const onHops = vi.fn()
    const onExit = vi.fn()
    render(<FocusBar note={note} whole shown={4} hops={1} onHops={onHops} onExit={onExit} />)
    const nav = screen.getByRole('navigation', { name: 'Focus' })
    expect(nav).toHaveTextContent('Mapacme/widgetsGotchasPort 8790 is taken')
    expect(screen.getByTestId('focus-count')).toHaveTextContent('4 notes in reach')
    await userEvent.click(screen.getByRole('radio', { name: '2 hops' }))
    expect(onHops).toHaveBeenCalledWith(2)
    await userEvent.click(screen.getByTestId('focus-back'))
    await userEvent.click(screen.getByRole('button', { name: /Exit focus/ }))
    expect(onExit).toHaveBeenCalledTimes(2)
  })

  it('leaves the repo out of the breadcrumb in one repo', () => {
    render(<FocusBar note={note} whole={false} shown={1} hops={2} onHops={vi.fn()} onExit={vi.fn()} />)
    expect(screen.getByRole('navigation', { name: 'Focus' })).toHaveTextContent('MapGotchasPort 8790 is taken')
    expect(screen.getByRole('radio', { name: '2 hops' })).toHaveAttribute('aria-checked', 'true')
  })
})

describe('NoteSheet', () => {
  it('is closed with no note, and open it names the note, its health and its links; a tap on a link focuses it', async () => {
    const onFocus = vi.fn()
    const props = { whole: false, outgoing: [other], incoming: [], hops: 1 as const, onHops: vi.fn(), onFocus, onExit: vi.fn() }
    const { rerender } = render(<NoteSheet note={null} {...props} />)
    expect(screen.queryByTestId('note-sheet')).not.toBeInTheDocument()
    rerender(<NoteSheet note={note} {...props} />)
    const sheet = await screen.findByTestId('note-sheet')
    expect(sheet).toHaveTextContent('Port 8790 is taken')
    expect(sheet).toHaveTextContent('Links to')
    await userEvent.click(screen.getByTestId('sheet-link'))
    expect(onFocus).toHaveBeenCalledWith(other.id)
    await userEvent.click(screen.getByTestId('sheet-exit'))
    expect(props.onExit).toHaveBeenCalled()
  })
})
