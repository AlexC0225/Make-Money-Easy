import { useEffect, useRef, useState } from 'react'

// Only opaque evidence identifiers are retained. Seeing a reminder never clears it.
const key = 'mme.desk.read.v1'
export function readEvidenceIds(): string[] {
  try {
    const data = JSON.parse(localStorage.getItem(key) ?? '[]')
    return Array.isArray(data) ? data.filter(id => typeof id === 'string') : []
  } catch {
    return []
  }
}

export function useReadEvidence(id?: string) {
  const element = useRef<HTMLElement>(null)
  const [prior] = useState(readEvidenceIds)
  const reviewed = !!id && prior.includes(id)
  useEffect(() => {
    if (reviewed || !id || !element.current || !window.IntersectionObserver) return
    let timer = 0
    const observer = new IntersectionObserver(([entry]) => {
      window.clearTimeout(timer)
      if (!entry.isIntersecting) return
      timer = window.setTimeout(() => {
        if (document.visibilityState !== 'visible') return
        const ids = readEvidenceIds()
        try {
          if (!ids.includes(id)) localStorage.setItem(key, JSON.stringify([...ids.slice(-249), id]))
        } catch {
          // Research remains usable when private browsing disables local storage.
        }
      }, 1200)
    })
    observer.observe(element.current)
    return () => { window.clearTimeout(timer); observer.disconnect() }
  }, [id, reviewed])
  return { element, reviewed }
}
