import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { clearResearchStock, companyFilterCode, stockLink } from '../strategies/researchStrategy'
import { api } from '../../api'
import { isApiError, request } from '../../api/client'
import { useSession } from '../../shared/session/session'
import './research-tools.css'
import { disclosureText } from './coverage'
import { ResearchSearch } from './ResearchSearch'
import { Panel } from '../../shared/ui/Panel'

type Company = { symbol: string; name: string }
type Statement = Company & {
  industry: string; revenue: number; yoy: number | null; mom: number | null
  prior_year_revenue: number | null; prior_month_revenue: number | null
}
type Announcement = Company & { announced_at: string; subject: string; description: string }
type Report<T> = { published: string; source: string; fetched_at: string; rows: T[] }
type Revenue = Report<Statement> & { period: string; stale: boolean }

const amount = (v: number | null) => v == null ? '—' : v.toLocaleString('zh-TW')
const rate = (v: number | null) => v == null ? '無可比基期' :
  v.toLocaleString('zh-TW', { style: 'percent', signDisplay: 'exceptZero', maximumFractionDigits: 2 })
const stamp = (v: string) => new Date(v).toLocaleString('zh-TW', { hour12: false, timeZone: 'Asia/Taipei' })

export function MarketEvidence({ view, symbol, scope = '' }: {
  view: 'revenue' | 'disclosures'; symbol: string; scope?: string
}) {
  const isRevenue = view === 'revenue'
  const { user, localPersonalMode } = useSession()
  const [params, setParams] = useSearchParams()
  const client = useQueryClient()
  const [draft, setDraft] = useState(symbol)
  const company = localPersonalMode ? symbol : ''
  const search = localPersonalMode ? company || params.get('q') || '' : draft
  function setSearch(value: string) {
    if (!localPersonalMode) return setDraft(value)
    const next = new URLSearchParams(params)
    clearResearchStock(next)
    if (value) next.set('q', value)
    else next.delete('q')
    setParams(next, { replace: true })
  }
  const [industry, setIndustry] = useState('')
  const [growing, setGrowing] = useState(false)
  const [limit, setLimit] = useState(18)
  const query = useQuery<Revenue | Report<Announcement>>({
    queryKey: ['market', view], staleTime: 300_000, retry: false,
    queryFn: () => isRevenue ? request<Revenue>('/market/revenue') : request<Report<Announcement>>('/market/disclosures'),
  })
  const saved = useQuery({ queryKey: ['watchlist', user?.id], queryFn: () => api.getWatchlist(user!.id), enabled: !!user })
  const watch = useMutation({
    mutationFn: (code: string) => api.addWatchlist(user!.id, code),
    onSuccess: () => Promise.all(['watchlist', 'daily-selection', 'research-exclusions'].map(key =>
      client.invalidateQueries({ queryKey: [key, user?.id] }))),
  })
  const report = query.data
  const metrics = report && 'period' in report ? report : null
  const industries = [...new Set(metrics?.rows.map(r => r.industry).filter(Boolean))].sort()
  const term = search.trim().toLocaleLowerCase()
  const code = localPersonalMode && (company || companyFilterCode(params))
  const list: (Statement | Announcement)[] = company && metrics ? metrics.rows
    : metrics ? metrics.rows.filter(r => (!industry || industry === r.industry) && (!growing || ((r.yoy ?? 0) > 0 && (r.mom ?? 0) > 0)))
      .sort((a, b) => b.revenue - a.revenue)
    : (report?.rows ?? []).map(row => 'subject' in row
      ? { ...row, subject: disclosureText(row.subject), description: disclosureText(row.description) } : row)
  const rows = list.filter(r => code ? r.symbol === code : [r.name, r.symbol, 'subject' in r ? r.subject : r.industry]
      .some(s => s?.toLowerCase().includes(term)))
  const title = isRevenue ? '上市公司月營收' : '上市公司重大訊息'
  const detail = isApiError(query.error) && typeof query.error.detail === 'string' ? query.error.detail : query.error?.message
  return <Panel title={company ? [company, rows[0]?.name].filter(Boolean).join(' ') : title}
    subtitle={company ? title : '台股公開資料'} action={
    <button type="button" className="secondary-button" disabled={query.isFetching} onClick={() => void query.refetch()}>重新讀取</button>
  }>
    {query.isPending && <p role="status">正在向證交所核對資料…</p>}
    {query.error && <p role="alert">{detail} {report && '以下保留上次查詢結果。'}</p>}
    {report && <>
      <div className="desk-asof">
        <strong>{metrics ? metrics.period + (metrics.stale ? ' 上期營收' : ' 月營收') : '每日彙整，非即時公告'}</strong>
        <span>出表 {report.published} 取得 {stamp(report.fetched_at)}（台灣時間） <a href={report.source} target="_blank" rel="noreferrer">證交所原始資料 ↗</a></span>
      </div>
      <div className="evidence-controls">
        <label>查詢<ResearchSearch value={search} placeholder={isRevenue ? '代碼、公司或產業' : '代碼、公司或公告主旨'}
          onChange={value => { setSearch(value); setLimit(18) }} /></label>
        {metrics && !company && <><label>產業<select value={industry} onChange={e => { setIndustry(e.target.value); setLimit(18) }}>
          <option value="">全部產業</option>{industries.map(v => <option key={v}>{v}</option>)}</select></label>
          <label className="evidence-check"><input type="checkbox" checked={growing} onChange={e => { setGrowing(e.target.checked); setLimit(18) }} />年增、月增皆為正</label></>}
        {company ? <Link to={stockLink(view, params, scope)} onClick={() => {
          setIndustry(''); setGrowing(false); setLimit(18)
        }}>查看全部公司</Link>
          : (search || industry || growing) && <button type="button" onClick={() => {
          setSearch(''); setIndustry(''); setGrowing(false); setLimit(18)
        }}>清除篩選</button>}
      </div>
      {!company && <small>{rows.length} 筆符合條件 {isRevenue ? '按單月營收由大至小排列。單月數字無法確認獲利是否改善。' : '按發言時間由新至舊排列，出表日期與發言日期可能不同。'}</small>}
      {!rows.length && <p>{company ? '本期月報沒有 ' + company + ' 的營收資料。' : '這一期資料中沒有符合的紀錄。'}
        {isRevenue ? '這裡只收錄上市公司月營收，不含上櫃公司與 ETF。' : '只查詢本批公告，未涵蓋歷史消息。'}</p>}
      {saved.isError && <p role="alert">關注清單無法載入。 <button type="button" disabled={saved.isFetching}
        onClick={() => void saved.refetch()}>重試關注清單</button></p>}
      <section className={company ? 'evidence-company' : 'evidence-list'}>
        {rows.slice(0, limit).map((r, i) => {
          const tracked = saved.data?.some(s => s.code === r.symbol)
          return <article className="evidence-row" key={r.symbol + '-' + i}>
            <div className="desk-asof">{!company && <Link to={stockLink(localPersonalMode ? view : 'chart', params, scope, r.symbol)}>{r.symbol} {r.name}</Link>}
              <span>{'industry' in r ? r.industry : stamp(r.announced_at)}</span></div>
            {'revenue' in r ? <>
              <div className="evidence-metrics">
                <span>營收（千元）<b>{amount(r.revenue)}</b></span>
                <span>年增率<b>{rate(r.yoy)}</b></span>
                <span>月增率<b>{rate(r.mom)}</b></span>
              </div>
              <details><summary>比較基期</summary>去年同期 {amount(r.prior_year_revenue)} 千元，上月 {amount(r.prior_month_revenue)} 千元。基期缺漏或不為正時不計算增減率。</details>
            </> : <details><summary>{r.subject}</summary><p>{r.description || '此則公告未提供說明。'}</p></details>}
            <div className="inline-actions">
              {localPersonalMode && !company && <Link to={stockLink('chart', params, scope, r.symbol)}>看走勢</Link>}
              {!company && <Link to={stockLink(isRevenue ? 'disclosures' : 'revenue', params, scope, r.symbol)}>
                {isRevenue ? '核對重大訊息' : '檢視月營收'}</Link>}
              {tracked ? <Link to="/research?view=watchlist">已關注</Link>
                : <button type="button" disabled={watch.isPending || !saved.isSuccess} onClick={() => watch.mutate(r.symbol)}>
                  {watch.isPending && watch.variables === r.symbol ? '加入中…' : '加入關注'}</button>}
            </div>
            {watch.error && watch.variables === r.symbol && <p role="alert">{watch.error.message}</p>}
          </article>
        })}
      </section>
      {rows.length > limit && <button type="button" className="ghost-button" onClick={() => setLimit(v => v + 18)}>顯示更多</button>}
    </>}
  </Panel>
}
