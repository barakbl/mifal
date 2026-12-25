import { createContext, useContext, type ReactNode } from 'react'

/**
 * The print view of one experiment: `/r/<repo>/lab/<N>?print=1`. The server opens it in Chromium to make the PDF (docs/lab.md,
 * "Export to PDF"). It is the page's own components with this context turned on, so the PDF cannot drift from the page. Kept free of
 * page imports: `App.tsx` loads it.
 */
export function isPrintView(pathname: string, search: string): boolean {
  return /^\/r\/[^/]+\/lab\/\d+\/?$/.test(pathname) && new URLSearchParams(search).get('print') === '1'
}

export const PrintContext = createContext(false)

/** True inside the print view: every stage is open and nothing can be pressed. */
export const usePrint = () => useContext(PrintContext)

/** Buttons, forms and links that act: shown on the screen, left out of the PDF. */
export function ScreenOnly({ children }: { children: ReactNode }) {
  return usePrint() ? null : <>{children}</>
}
