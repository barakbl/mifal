// The Approve step's screens list (#612, #1410).
import type { ShotsStatus } from './design'

export type ScreenStatusName = 'not reviewed' | 'has open items' | 'approved' | 'not needed'
export interface ScreenStateShots { state: string; file: string; reached: boolean; override: string }
/** One screen of the brief on the screens list (#612) */
export interface ScreenStatus {
  screen: string
  status: ScreenStatusName
  /** "changed by v3: …" after a reopen; the reasons of a not-needed screen */
  reason: string
  /** the version an approved screen was approved on (its thumbnails come from there) */
  version: string
  states: ScreenStateShots[]
  open_items: number
  /** how many of the open changes the owner approved and that are not applied yet (#1413) */
  approved_items?: number
  review?: import('./design-review').ReviewBadgeName | null; reviewed_in?: string
}
/** The newest approval that dropped changes and was not undone: shown with Undo (#1413) */
export interface DroppedChanges { batch: string; count: number; screens: string[] }
export interface ScreensState {
  screens: ScreenStatus[]; version: string; dropped?: DroppedChanges | null
  /** The screenshots of the newest version (absent on an older server: the page then only trusts the finish gate). */
  shots_status?: ShotsStatus; shots_error?: string
  /** Any review of the option ended normally; a review of the newest version runs; why its newest review failed. */
  reviewed?: boolean; review_running?: boolean; review_error?: string
}
/** `POST .../screens/approve`: `drop` or `carry` name every open change of the screen the owner saw in the list */
export interface ApproveScreenExtra { drop?: string[]; carry?: string[]; batch?: string }
