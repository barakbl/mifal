import { useEffect } from 'react'

const SUFFIX = 'mifal'

/** Sets document.title to "<parts joined by ·> · mifal" and restores the previous title on unmount. */
export function usePageTitle(parts: (string | null | undefined | false)[]) {
  const title = [...parts.filter((p): p is string => !!p), SUFFIX].join(' · ')
  useEffect(() => {
    const prev = document.title
    document.title = title
    return () => { document.title = prev }
  }, [title])
}
