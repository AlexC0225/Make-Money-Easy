import type { BacktestJob, CandidateBacktestContext } from '../../api/contracts'

export function withResearchContext(path: string, context: URLSearchParams, source?: CandidateBacktestContext) {
  const [pathname, query] = path.split('?')
  const next = new URLSearchParams(query)
  for (const key of ['symbol', 'owner', 'origin', 'candidate_batch', 'candidate_code', 'candidate_strategy', 'candidate_context', 'view']) {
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

export function backtestJobUrl(path: string, job: BacktestJob, context = new URLSearchParams()) {
  const actual = new URLSearchParams(context)
  actual.delete('candidate_batch'); actual.delete('candidate_code')
  if (job.request.codes.length !== 1 || actual.get('symbol') !== job.request.codes[0]) actual.delete('origin')
  if (job.request.codes.length === 1) actual.set('symbol', job.request.codes[0])
  else actual.delete('symbol')
  actual.set('candidate_strategy', job.request.strategy_name)
  return withResearchContext(path, actual, job.source_candidate)
}
