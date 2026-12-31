import { useState } from 'react'
import './IntradayResearch.css'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../../api'
import { QueryStatus } from '../../shared/ui/QueryStatus'
import { QuoteQuality } from '../market/QuoteQuality'
import { formatCurrency } from '../../shared/format'
import { MinuteDataCapabilities } from './MinuteDataCapabilities'

export function IntradayResearch() {
  const queryClient = useQueryClient()
  const [draft, setDraft] = useState('2330')
  const [code, setCode] = useState('')
  const capabilities = useQuery({ queryKey: ['research-capabilities'], queryFn: api.getResearchCapabilities,
    staleTime: 30_000, retry: false })
  const quote = useQuery({ queryKey: ['intraday-observation', code],
    queryFn: () => api.getQuote(code, { forceRefresh: true }), enabled: Boolean(code), retry: false,
    // QuoteQuality continuously assesses the price age. Query cache age is not
    // evidence that a source price is stale; updates here are requested by the member.
    staleTime: Infinity, refetchOnWindowFocus: false })
  return <section className="intraday-research" aria-label="盤中研究能力">
    <QueryStatus query={capabilities} label="研究能力" />
    <p>{capabilities.data?.intraday.reason ?? '尚未取得研究能力，暫不開放盤中回測。'}</p>
    <button type="button" className="secondary-button" disabled>盤中回測</button>
    <MinuteDataCapabilities />
    <form onSubmit={(event) => {
      event.preventDefault()
      const next = draft.trim().toUpperCase()
      void queryClient.invalidateQueries({ queryKey: ['intraday-observation', next], exact: true, refetchType: 'none' })
      if (next === code) void quote.refetch(); else setCode(next)
    }}>
      <label>盤中觀察股票<input aria-label="盤中觀察股票" value={draft} onChange={(event) => setDraft(event.target.value)} required pattern="[0-9A-Za-z]+" /></label>
      <button type="submit" className="primary-button" disabled={quote.isFetching || !draft.trim()}>取得觀察報價</button>
    </form>
    {code ? <QueryStatus query={quote} label="觀察報價" /> : null}
    {code && quote.data ? <section aria-label="盤中報價觀察">
      <h3>{code} · 盤中觀察</h3>
      <p>觀察價格：{quote.data.latest_trade_price == null ? '無可用價格' : formatCurrency(quote.data.latest_trade_price)}</p>
      <p>資料粒度：報價快照；不是歷史分鐘線。</p>
      <QuoteQuality key={`${code}-${quote.dataUpdatedAt}`} quote={quote.data} receivedAt={quote.dataUpdatedAt} />
      <p>此報價僅供觀察，未執行分鐘線策略或歷史驗證。</p>
    </section> : null}
  </section>
}
