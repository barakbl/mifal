// Mirrors server/src/mifal/schemas/surprise.py (Surprise me, #1147).

import type { Idea } from './ideas'

export type SurpriseSize = 'small' | 'medium' | 'bold'
export type SurpriseRisk = 'low' | 'medium' | 'high'
export type SurpriseState = 'saved' | 'running' | 'queued' | 'held'

export interface SurpriseEvidence { kind: string; ref: string; label: string }

export interface SurpriseCard {
  id: string
  title: string
  size: SurpriseSize
  problem: string
  shape: string
  risk: SurpriseRisk
  risk_reason: string
  good: string[]
  bad: string[]
  ugly: string[]
  board: string
  board_cost_usd: number | null
  evidence: SurpriseEvidence[]
}

export interface SurpriseRound { round: number; cards: SurpriseCard[]; cost_usd: number; empty: boolean; note: string }
export interface SurpriseTicket { number: number; url: string; board: string }
export interface SurpriseTaken { idea: Idea; ticket: SurpriseTicket | null; state: SurpriseState; warning: string }
export interface SurpriseBoard { id: string; name: string; median_cost_usd: number | null }
export interface SurpriseEstimate { cost_usd: number; boards: SurpriseBoard[] }
