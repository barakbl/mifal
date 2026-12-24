export type Measured = { rule: 'off-center' | 'overlap' | 'safe-area' | 'popup-outside' | 'popup-off-center'; detail: string; key: string }
export const CONTROL_SELECTOR: string
export const POPUP_SELECTOR: string
export const CENTRED_POPUP_SELECTOR: string
export const LAYOUT_ALLOW: string
export function measureLayout(args: readonly [string[], string, string?]): Measured[]
export function measurePopups(args: readonly [string, string, string?, { left: number; right: number }?]): Measured[]
