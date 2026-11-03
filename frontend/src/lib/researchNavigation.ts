import type { CandidateBacktestContext } from '../types/api'

export function withResearchContext(path: string, context: URLSearchParams, source?: CandidateBacktestContext) {
  const [pathname, query] = path.split('?')
  const next = new URLSearchParams(query)
  for (const key of ['symbol', 'candidate_batch', 'candidate_code', 'candidate_strategy', 'candidate_context', 'view']) {
    const value = context.get(key)
    if (value) next.set(key, value)
  }
  if (source) {
    next.set('candidate_batch', source.batch_id)
    next.set('candidate_code', source.stock_code)
    next.set('candidate_strategy', source.strategy_name ?? source.strategy?.name ?? '')
  }
  const symbol = next.get('candidate_code') ?? next.get('symbol')
  if (symbol) next.set('symbol', symbol)
  return `${pathname}${next.size ? `?${next}` : ''}`
}
