import { describe, expect, it } from 'vitest'
import { mapNote } from '../testData'
import { searchNotes, splitMatch } from './search'

const notes = [
  mapNote({ id: 'g/port', title: 'Port 8790 is taken', summary: 'the e2e server' }),
  mapNote({ id: 'g/sed', title: 'macOS sed needs an empty backup argument', summary: '' }),
  mapNote({ id: 'g/other', title: 'Something else', summary: 'mentions the port once' }),
]

describe('searchNotes', () => {
  it('matches title, summary and id, case-insensitively, title first', () => {
    expect(searchNotes(notes, 'PORT').map((n) => n.id)).toEqual(['g/port', 'g/other'])
    expect(searchNotes(notes, 'g/sed').map((n) => n.id)).toEqual(['g/sed'])
  })
  it('needs every word', () => {
    expect(searchNotes(notes, 'sed backup').map((n) => n.id)).toEqual(['g/sed'])
    expect(searchNotes(notes, 'sed port')).toEqual([])
  })
  it('finds nothing for an empty or nonsense query, and respects the filter', () => {
    expect(searchNotes(notes, '  ')).toEqual([])
    expect(searchNotes(notes, 'zzzz')).toEqual([])
    expect(searchNotes(notes, 'port', (n) => n.id !== 'g/port').map((n) => n.id)).toEqual(['g/other'])
  })
  it('splits the title around the match', () => expect(splitMatch('Port 8790', 'rt 8')).toEqual(['Po', 'rt 8', '790']))
})
