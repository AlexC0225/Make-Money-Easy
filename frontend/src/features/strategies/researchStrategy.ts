import { coverageRules } from '../market/coverage'

export const defaultResearchStrategy = 'sma200_trend'

// A complete Taiwan company code can follow the user across tabs. Free text
// (e.g. part of a company name or an announcement) stays in its own filter.
export function companyFilterCode(params: URLSearchParams) {
  const view = params.get('view')
  const term = params.get('q')?.trim() ?? ''
  return (view === 'revenue' || view === 'disclosures') && /^\d{4}$/.test(term) ? term : ''
}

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

// Only the same Taiwanese stock can carry a selected rule between research tools.
export function stockLink(view: string, params: URLSearchParams, owner: string, symbol = '') {
  const next = new URLSearchParams({ view })
  if (['chart', 'revenue', 'disclosures'].includes(view) && /^\d/.test(symbol)) {
    next.set('symbol', symbol)
    const rule = params.get('candidate_strategy')
    if (symbol === (params.get('candidate_code') || params.get('symbol')) && rule && Object.hasOwn(coverageRules, rule)) {
      next.set('candidate_strategy', rule)
    }
  }
  if (owner) next.set('owner', owner)
  return '/research?' + next
}

export function clearResearchStock(params: URLSearchParams) {
  for (const key of ['symbol', 'candidate_code', 'candidate_strategy', 'candidate_batch', 'origin']) params.delete(key)
}

/** Carry the instrument being studied without borrowing a symbol from another market. */
export function validationContext(pathname: string, params: URLSearchParams, owner: string) {
  const selected = pathname === '/research' || pathname.startsWith('/backtests')
  const view = selected ? params.get('view') : null
  const symbol = selected ? (params.get('candidate_code') ?? params.get('symbol') ?? companyFilterCode(params)).trim().toUpperCase() : null
  const us = view === 'us' || view === 'us-backtest' || ((view === 'candidates' || view === 'intraday') && params.get('market') === 'US')
  const mode = us ? 'us-backtest' : view === 'validation' ? 'validation'
    : symbol || view === 'backtest' || pathname.startsWith('/backtests') ? 'backtest' : 'validation'
  const next = new URLSearchParams({ view: mode, owner })
  if (!selected) return next
  if (symbol && (us ? /^[A-Z]/ : /^\d/).test(symbol)) {
    next.set('symbol', symbol)
    const origin = params.get('origin')
    if (origin === 'opportunity' || origin === 'event') next.set('origin', origin)
  } else if (us && params.has('symbol')) {
    next.set('symbol', '')
  }
  if (params.has('candidate_strategy') || params.has('candidate_batch')) {
    next.set('candidate_strategy', researchStrategy(params))
  }
  if (us) {
    if (params.get('source') === 'csv') next.set('source', 'csv')
    if (params.get('end_date')) next.set('end_date', params.get('end_date')!)
  }
  return next
}
