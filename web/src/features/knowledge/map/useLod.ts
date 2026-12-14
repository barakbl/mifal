import { useViewportStore } from '@xyflow/react'
import { lodOf, type Lod } from './style'

/** The level of detail only changes when the zoom crosses a threshold, so a pan or zoom re-renders no box in between. */
export const useLod = (): Lod => useViewportStore((s) => lodOf(s.transform[2]))
