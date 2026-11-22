import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { WorkflowGraph } from '@/lib/api/types'
import { layoutThumbnail, TemplateThumbnail, THUMB_H, THUMB_W } from './TemplateThumbnail'

const node = (id: string, type: 'start' | 'agent' | 'end', x: number, y: number) =>
  ({ id, type, name: id, position: { x, y }, ...(type === 'start' ? { trigger_label: 'go' } : type === 'end' ? { final_label: null } : { agent: null, model: null }) }) as WorkflowGraph['nodes'][number]
const edge = (id: string, source: string, target: string) => ({ id, source, target, outcome: 'pass', label: null, max_retries: null }) as WorkflowGraph['edges'][number]

describe('layoutThumbnail', () => {
  it('handles an empty graph', () => {
    expect(layoutThumbnail({ nodes: [], edges: [] })).toEqual({ nodes: [], edges: [] })
  })

  it('centres a single node', () => {
    const { nodes } = layoutThumbnail({ nodes: [node('a', 'start', 500, -200)], edges: [] })
    expect(nodes).toHaveLength(1)
    expect(nodes[0].x + nodes[0].w / 2).toBeCloseTo(THUMB_W / 2)
    expect(nodes[0].y + nodes[0].h / 2).toBeCloseTo(THUMB_H / 2)
  })

  it('keeps every node inside the box and drops dangling edges', () => {
    const g = { nodes: [node('a', 'start', 0, 0), node('b', 'agent', 900, 300), node('c', 'end', 1800, 0)], edges: [edge('e1', 'a', 'b'), edge('e2', 'b', 'c'), edge('bad', 'b', 'zzz')] }
    const { nodes, edges } = layoutThumbnail(g)
    for (const n of nodes) {
      expect(n.x).toBeGreaterThanOrEqual(0)
      expect(n.y).toBeGreaterThanOrEqual(0)
      expect(n.x + n.w).toBeLessThanOrEqual(THUMB_W)
      expect(n.y + n.h).toBeLessThanOrEqual(THUMB_H)
    }
    expect(nodes[0].x).toBeLessThan(nodes[1].x)
    expect(nodes[1].x).toBeLessThan(nodes[2].x)
    expect(edges.map((e) => e.id)).toEqual(['e1', 'e2'])
  })
})

describe('TemplateThumbnail', () => {
  it('renders one rect per node, coloured by type, and one line per edge', () => {
    render(<TemplateThumbnail graph={{ nodes: [node('a', 'start', 0, 0), node('b', 'agent', 100, 0)], edges: [edge('e', 'a', 'b')] }} />)
    expect(screen.getByRole('img')).toHaveAccessibleName('Graph preview with 2 nodes')
    const rects = screen.getAllByTestId('thumb-node')
    expect(rects.map((r) => r.getAttribute('data-type'))).toEqual(['start', 'agent'])
    expect(screen.getAllByTestId('thumb-edge')).toHaveLength(1)
  })
})

describe('TemplateThumbnail kinds', () => {
  it('marks check nodes that follow the profile with their kind', () => {
    const check = { id: 'c', type: 'check', name: 'Tests', position: { x: 100, y: 0 }, check_id: null, check_kind: 'typecheck' } as WorkflowGraph['nodes'][number]
    const plain = { id: 'p', type: 'check', name: 'Script', position: { x: 200, y: 0 }, check_id: null } as WorkflowGraph['nodes'][number]
    render(<TemplateThumbnail graph={{ nodes: [node('a', 'start', 0, 0), check, plain], edges: [] }} />)
    expect(layoutThumbnail({ nodes: [check, plain], edges: [] }).nodes.map((n) => n.kind)).toEqual(['typecheck', undefined])
    const marks = screen.getAllByTestId('thumb-kind')
    expect(marks).toHaveLength(1)
    expect(marks[0]).toHaveTextContent('TC')
    expect(screen.getAllByTestId('thumb-node').find((n) => n.getAttribute('data-kind'))).toHaveAttribute('data-kind', 'typecheck')
  })
})
