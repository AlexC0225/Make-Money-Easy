import { coverageRules } from '../market/coverage'

export const defaultResearchStrategy = 'sma200_trend'

export function researchStrategy(params: URLSearchParams, preserveBatch = true) {
  const key = params.get('candidate_strategy') ?? ''
  if (preserveBatch && params.has('candidate_batch') && key) return key
  return Object.hasOwn(coverageRules, key) ? key : defaultResearchStrategy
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
