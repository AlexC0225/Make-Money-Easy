import { request } from '../../api/client'

export type TapeMarket = 'TW' | 'US'
export type Instrument = { market: TapeMarket; symbol: string; name?: string }
export type SessionBar = { time: number; open: number; high: number; low: number; close: number; volume: number | null }
export type Session = {
  market: TapeMarket
  symbol: string
  provider_symbol: string
  currency: 'TWD' | 'USD'
  source: string
  timezone: 'Asia/Taipei' | 'America/New_York'
  session_date: string
  session_start: number
  session_end: number
  as_of: number
  fetched_at: number
  previous_close: number | null
  bars: SessionBar[]
  warning: string | null
}

export function tapeLink(symbol: string, market: string, owner?: string, strategy?: string | null) {
  const params = new URLSearchParams({ view: 'intraday', market: market === 'US' || market === 'USD' ? 'US' : 'TW', symbol })
  if (owner) params.set('owner', owner)
  if (strategy) params.set('candidate_strategy', strategy)
  return '/research?' + params
}

export const keyOf = (item: Instrument) => item.market + ':' + item.symbol
export const quotePrice = (value?: number | null) => value == null ? '—'
  : value.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: value < 10 ? 4 : 2 })
export const clockTime = (time: number, zone: string) => new Date(time * 1000).toLocaleTimeString('en-GB', {
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23', timeZone: zone,
})

export function seriesQuery({ market, symbol }: Instrument) {
  return {
    queryKey: ['session-bars', market, symbol],
    queryFn: async ({ signal }: { signal: AbortSignal }) => {
      const value = await request<Session>('/market/intraday', {
        params: { symbol, market }, signal, cache: 'no-store',
      })
      if (!value?.bars?.length || value.symbol !== symbol || value.market !== market) {
        throw new Error('沒有符合此標的的分時資料。')
      }
      return value
    },
    staleTime: 55_000, retry: false, refetchIntervalInBackground: false, gcTime: 5 * 60_000,
  }
}

export function instrumentOf(symbol: string, market: string, name?: string): Instrument {
  const us = market === 'US' || market === 'USD'
  const code = symbol.toUpperCase().trim()
  return { market: us ? 'US' : 'TW', symbol: us ? code.replace('.', '-') : code, name }
}

export function sessionChange(data: Session) {
  if (!data.previous_close) return null
  const diff = data.bars.at(-1)!.close - data.previous_close
  const pct = diff / data.previous_close * 100
  return { direction: diff > 0 ? 'rise' : diff < 0 ? 'fall' : '',
    amount: (diff > 0 ? '+' : '') + diff.toFixed(data.bars.at(-1)!.close < 10 ? 4 : 2), pct: (diff > 0 ? '+' : '') + pct.toFixed(2) + '%' }
}

// Compare with the market clock, never with the time a cached response arrived.
export function sessionStatus(data: Session, now: number) {
  const observed = Math.max(now, data.fetched_at)
  const lag = Math.max(0, Math.floor((Math.min(data.session_end, observed) - data.as_of) / 60))
  if (observed >= data.session_end + 60) {
    return lag > 1 ? '歷史行情 · 尾段缺資料' : '最近交易日'
  }
  if (data.source === 'Yahoo 股市' && observed < data.session_end &&
    Math.floor(data.as_of / 60) === Math.floor(observed / 60)) return '本分鐘更新中'
  return lag > 0 ? '行情落後約 ' + lag + ' 分鐘' : '最新一筆 · 可能延遲'
}

export function sessionEvents(bars: SessionBar[], previous: number | null) {
  let high = bars[0].high
  let low = bars[0].low
  const events: { label: string; value: number; time: number }[] = []
  bars.forEach((row, index) => {
    if (!index) return
    const add = (label: string, value: number) => events.push({ label, value, time: row.time })
    if (row.high > high) add('創盤中新高', row.high)
    if (row.low < low) add('創盤中新低', row.low)
    high = Math.max(high, row.high)
    low = Math.min(low, row.low)
    const before = bars[index - 1]
    if (previous && row.time - before.time <= 90) {
      if (before.close <= previous && row.close > previous) add('回到昨收之上', row.close)
      if (before.close >= previous && row.close < previous) add('跌至昨收之下', row.close)
    }
  })
  return events.reverse()
}
