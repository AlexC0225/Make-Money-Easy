export const defaultResearchStrategy = 'tw_trend_strength_long'

export function researchStrategy(params: URLSearchParams, integrated = true) {
  // Early candidate links omitted the strategy when the workspace defaulted to RSI.
  return params.get('candidate_strategy') || (integrated && !params.has('candidate_batch')
    ? defaultResearchStrategy : 'connors_rsi2_long')
}

export function withResearchStrategy(params: URLSearchParams, name: string) {
  const next = new URLSearchParams(params)
  const symbol = next.get('candidate_code')
  if (symbol) next.set('symbol', symbol)
  for (const key of ['candidate_code', 'candidate_batch', 'candidate_industry', 'candidate_offset', 'job', 'validation_id']) {
    next.delete(key)
  }
  next.set('candidate_strategy', name)
  return next
}
