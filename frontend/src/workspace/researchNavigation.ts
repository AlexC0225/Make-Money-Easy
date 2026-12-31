import { stockLink } from '../features/strategies/researchStrategy'

export const marketViews = { market: '盤後總覽', industry: '產業強弱', coverage: '資料範圍' }
export const companyViews = { revenue: '基本面', chart: '個股判讀', disclosures: '公司事件', us: '美股研究' }

// The header and the second row must agree even on old industry bookmarks.
export function researchView(params: URLSearchParams) {
  const view = params.get('view')
  return view === 'candidates' && params.get('candidate_industry') ? 'industry' : view
}

export function companyHome(context: URLSearchParams, owner: string) {
  if (context.get('view') === 'us-backtest') {
    const next = new URLSearchParams(context)
    next.set('view', 'us')
    return '/research?' + next
  }
  return stockLink('revenue', context, owner, context.get('symbol') ?? '')
}

export function marketLink(view: string, params: URLSearchParams) {
  const next = new URLSearchParams({ view })
  const industry = params.get('industry') || params.get('candidate_industry')
  if (industry) next.set('industry', industry)
  if (params.get('owner')) next.set('owner', params.get('owner')!)
  return '/research?' + next
}
