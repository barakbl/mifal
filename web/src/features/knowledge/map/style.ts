import type { BrainMapNote } from '@/lib/api/types'

/** The clusters of the map, in the order they are placed around the hub. A note's cluster is its type folder. */
export const CLUSTERS = ['hub', 'how-to-run', 'gotcha', 'convention', 'decision', 'topic', 'note'] as const
export type Cluster = (typeof CLUSTERS)[number]

export const CLUSTER_LABEL: Record<Cluster, string> = {
  hub: 'Hub', 'how-to-run': 'How to run', gotcha: 'Gotchas', convention: 'Conventions', decision: 'Decisions', topic: 'Topics', note: 'Other',
}

export function clusterOf(n: Pick<BrainMapNote, 'cluster'>): Cluster {
  return (CLUSTERS as readonly string[]).includes(n.cluster) ? (n.cluster as Cluster) : 'note'
}

/** Colour = type. The tokens live in map.css (light and dark). */
export const clusterColor = (c: Cluster) => `var(--map-${c})`

export type BoxSize = 1 | 2 | 3
export const BOX: Record<BoxSize, { w: number; h: number }> = { 1: { w: 200, h: 84 }, 2: { w: 224, h: 92 }, 3: { w: 248, h: 100 } }

/** How much agents use a note: the times it was opened and cited. */
export const usageOf = (n: Pick<BrainMapNote, 'opened' | 'cited'>) => n.opened + n.cited

/** Size = usage on a log scale into three sizes (0-1 uses → 1, 2-10 → 2, 11+ → 3); the hub is never the smallest. */
export function boxSize(n: Pick<BrainMapNote, 'opened' | 'cited' | 'is_hub'>): BoxSize {
  const l = Math.log2(1 + usageOf(n))
  const s: BoxSize = l < 1.5 ? 1 : l < 3.5 ? 2 : 3
  return n.is_hub ? (Math.max(s, 2) as BoxSize) : s
}

/** Level of detail from the zoom: 0 full box, 1 title only, 2 colour chip, 3 chip with the links hidden. */
export type Lod = 0 | 1 | 2 | 3
export const lodOf = (zoom: number): Lod => (zoom >= 0.6 ? 0 : zoom >= 0.3 ? 1 : zoom >= 0.2 ? 2 : 3)
/** Above this many links, they are not drawn when zoomed far out. */
export const MANY_EDGES = 600

/** The label of the notes that belong to no repo (`topics/…`) in the whole-brain map. */
export const SHARED_REPO = 'Shared topics'
const REPO_PATH = /^repos\/([^/]+\/[^/]+)\//

/** The repo a note belongs to: from its path (`repos/<owner>/<name>/…`), else the shared topics. */
export function repoOf(n: Pick<BrainMapNote, 'id' | 'repos'>): string {
  return REPO_PATH.exec(n.id)?.[1] ?? SHARED_REPO
}

/** Repo colours of the whole-brain map: `--map-repo-0..5` (map.css, light and dark). */
export const REPO_COLORS = 6
export const repoColor = (i: number) => `var(--map-repo-${i % REPO_COLORS})`

/** The two levels of detail of the map: one circle per cluster, or the boxes of the notes. */
export type MapLevel = 'clusters' | 'notes'
/** Zooming in past `TO_NOTES` times the zoom that fits the circles opens the boxes; zooming out below `TO_CLUSTERS` times
 *  the zoom that fits all the boxes goes back to the circles. */
export const ZOOM_LEVEL = { TO_NOTES: 1.6, TO_CLUSTERS: 0.72 } as const
/** What the zoom control reads: "Clusters" when zoomed out, else the zoom in percent. */
export const levelLabel = (level: MapLevel, zoom: number) => (level === 'clusters' ? 'Clusters' : `${Math.round(zoom * 100)}%`)
