import { useState } from 'react'
import { ArrowDown, ArrowUp, ArrowUpDown, ChartNoAxesCombined, X } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { WatchlistItem, WatchQuote } from '../../api/contracts'
import { quotePrice, tapeLink } from '../intraday/session'

type SortKey = 'close' | 'change_pct'
type Props = {
  stocks: WatchlistItem[]
  quotes?: WatchQuote[]
  market: WatchQuote['market']
  owner?: string
  busy: boolean
  excluded: string[]
  onRemove: (stock: WatchlistItem) => void
}

function Trend({ closes }: { closes: number[] }) {
  if (closes.length < 2) return <span className="wl-muted">—</span>
  const low = Math.min(...closes)
  const range = Math.max(...closes) - low
  const points = closes.map((price, i) => [
    i * 118 / (closes.length - 1), range ? 29 - (price - low) * 26 / range : 16,
  ].join(',')).join(' ')
  const last = closes.at(-1)!
  return <svg viewBox="-2 0 122 32" role="img" className="wl-trend"
    aria-label={'最近 ' + closes.length + ' 筆收盤，從 ' + quotePrice(closes[0]) + ' 到 ' + quotePrice(last)}>
    <polyline fill="none" stroke="currentColor" strokeWidth="1.8" points={points} strokeLinejoin="round" strokeLinecap="round" />
  </svg>
}

function move(value?: number | null) {
  if (value == null) return <span className="wl-muted">—</span>
  return <span className={value > 0 ? 'rise' : value < 0 ? 'fall' : ''}>
    {value > 0 && '+'}{(value * 100).toFixed(2)}%
  </span>
}

export function WatchTable({ stocks, quotes, market, owner, busy, excluded, onRemove }: Props) {
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>()
  const priceMap = new Map(quotes?.filter(q => q.market === market).map(q => [q.code, q]))
  const rows = stocks.map(stock => ({ stock, quote: priceMap.get(stock.code) }))
  if (sort) rows.sort((a, b) => {
    const x = a.quote?.[sort.key]
    const y = b.quote?.[sort.key]
    if (x == null || y == null) return Number(x == null) - Number(y == null)
    return sort.desc ? y - x : x - y
  })
  const us = market === 'US'
  const sources = [...new Set(rows.flatMap(row => row.quote ? [row.quote.source] : []))]
  function heading(key: SortKey, text: string) {
    const active = sort?.key === key
    const Icon = !active ? ArrowUpDown : sort.desc ? ArrowDown : ArrowUp
    return <th scope="col" className="wl-number" aria-sort={!active ? 'none' : sort.desc ? 'descending' : 'ascending'}>
      <button type="button" onClick={() => setSort(!active ? { key, desc: true } : sort.desc ? { key, desc: false } : undefined)}>
        {text} <Icon aria-hidden="true" size={13} />
      </button>
    </th>
  }
  return <>
    <table className="wl-table" aria-label={(us ? '美股' : '台股') + '關注清單'}>
      <thead><tr>
        <th scope="col">標的</th>
        {heading('close', '收盤價 · ' + (us ? 'USD' : 'TWD'))}
        {heading('change_pct', '單日漲跌')}
        <th scope="col" className="wl-series">近 20 日收盤</th>
        <th scope="col" className="wl-date">收盤日</th>
        <th scope="col" className="wl-links">操作</th>
      </tr></thead>
      <tbody>{rows.map(({ stock, quote }) => {
        const symbol = stock.code
        const name = us ? '美股研究' : stock.name
        const query = new URLSearchParams({ view: us ? 'us' : 'chart', symbol })
        if (owner) query.set('owner', owner)
        const issue = quotes && !quote ? '尚無收盤資料' : quote?.issue
        return <tr key={symbol}>
          <td className="wl-name">
            <Link to={'/research?' + query} aria-label={symbol + ' ' + name}>
              <span>{symbol}</span> {!us && <b>{stock.name}</b>}
            </Link>
            {stock.industry && <small>{stock.industry}</small>}
            {!us && excluded.includes(symbol) && <small className="wl-issue">已排除研究</small>}
            {stock.note && <small>{stock.note}</small>}
          </td>
          <td className="wl-number wl-close">{quotePrice(quote?.close)}</td>
          <td className="wl-number wl-change">{move(quote?.change_pct)}</td>
          <td className="wl-series"><Trend closes={quote?.closes ?? []} /></td>
          <td className="wl-date">{quote?.as_of && <time dateTime={quote.as_of}>{quote.as_of}</time>}
            {!quote?.as_of && !issue && '—'}
            {issue && <small className="wl-issue">{issue}</small>}
          </td>
          <td className="wl-links">
            <div>
              {owner && <Link to={tapeLink(symbol, market, owner) + '&group=watch'} aria-label={symbol + ' 分時走勢'}>
                <ChartNoAxesCombined size={15} aria-hidden="true" />分時走勢
              </Link>}
              <button type="button" disabled={busy} title="移除關注" aria-label={'移除關注 ' + symbol}
                onClick={() => onRemove(stock)}><X size={17} aria-hidden="true" /></button>
            </div>
          </td>
        </tr>
      })}</tbody>
    </table>
    {sources.length > 0 && <small className="wl-source">{sources.join('、')} · 收盤日依{us ? '紐約' : '台北'}時間，走勢僅顯示連續交易日。</small>}
  </>
}
