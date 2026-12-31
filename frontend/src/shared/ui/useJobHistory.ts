import { useLayoutEffect, useRef } from 'react'
import { useSearchParams } from 'react-router-dom'

// Focus only after the router commits the selected row, never on an automatic refresh.
export function useJobHistory(prefix: 'sync' | 'automation') {
  const [params, setParams] = useSearchParams()
  const key = prefix + '_run'
  const page = prefix + '_offset'
  const runId = params.get(key)
  const raw = Number(params.get(page))
  const offset = Number.isSafeInteger(raw) && raw > 0 ? raw : 0
  const listRef = useRef<HTMLElement>(null)
  const detailRef = useRef<HTMLElement>(null)
  const previous = useRef({ runId, offset })

  useLayoutEffect(() => {
    if (previous.current.runId === runId && previous.current.offset === offset) return
    previous.current = { runId, offset }
    const target = runId ? detailRef.current : listRef.current
    target?.focus({ preventScroll: true })
    target?.scrollIntoView({ block: 'start' })
  }, [runId, offset])

  function select(id: string | null, start = offset) {
    const next = new URLSearchParams(params)
    if (id) next.set(key, id)
    else next.delete(key)
    if (start) next.set(page, String(start))
    else next.delete(page)
    setParams(next)
  }

  return { runId, offset, detailRef, listRef, select }
}
