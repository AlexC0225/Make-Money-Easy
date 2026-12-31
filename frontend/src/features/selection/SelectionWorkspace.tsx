import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { WatchButton } from '../market/WatchButton'
import { RuleExit } from '../market/StockReading'
import { coverageRules } from '../market/coverage'
import { ScopePicker } from '../../workspace/ScopePicker'
import { isApiError, request } from '../../api/client'
import { usePublicResearch, type PublicReport } from '../holdings/holdingResearch'
import { useOpportunities, type SelectionBatch } from './selection'
import { PublicResearch } from '../holdings/ResearchReport'

function message(error: Error) {
  return isApiError(error) && [409, 503].includes(error.status) && typeof error.detail === 'string'
    ? error.detail : error.message
}

function CompanyEvidence({ code, batch }: { code: string; batch: SelectionBatch }) {
  async function read(revision?: string) {
    const data = await request<PublicReport & { batch_id: string }>('/selection/research', {
      method: 'POST', cache: 'no-store',
      body: JSON.stringify({ code, owner: batch.owner, batch_id: batch.batch_id,
        generate: !!revision, expected_revision: revision }),
    })
    if (data.symbol !== code || data.batch_id !== batch.batch_id) throw new Error('選股批次已變動。')
    return data
  }
  const research = usePublicResearch('TWD', code, batch.owner, ['selection', batch.batch_id], read, false)
  return <div className="rr rr-drawer">
    {!research.data && !research.error && !research.loading
      ? <button type="button" className="rr-button" onClick={research.refresh}>查閱公開資料</button>
      : <PublicResearch research={research} us={false} wide={false} />}
  </div>
}

export function SelectionWorkspace() {
  const [params, setParams] = useSearchParams()
  const [limit, setLimit] = useState(3)
  const [term, setTerm] = useState('')
  const [filter, setFilter] = useState('')
  const [industry, setIndustry] = useState('')
  const { coverage, ordered, held, watching, updates, scope, owners, evidence, loading, hiddenCount, incomplete } = useOpportunities()
  const client = useQueryClient()
  const refresh = useMutation({
    mutationFn: () => request('/selection/refresh', { params: { owner: owners[0] }, method: 'POST' }),
    onSuccess: () => Promise.all([
      client.invalidateQueries({ queryKey: ['daily-selection'] }),
      client.invalidateQueries({ queryKey: ['market', 'coverage'] }),
    ]),
    retry: false,
  })
  const data = coverage.data
  const matches = ordered.filter(s => (!filter || s.matched_strategies.includes(filter))
    && (!industry || s.industry === industry) && (s.code + s.name).includes(term.trim().toUpperCase()))
  if (filter) matches.sort((a, b) => a.ranks[filter] - b.ranks[filter])
  const list = matches.slice(0, limit)
  const selected = list.find(s => s.code === params.get('symbol')) ?? list[0]
  const batch = selected && evidence.get(selected.code)
  const active = filter || selected?.matched_strategies[0]
  const industries = [...new Set(ordered.map(row => row.industry))].sort()
  const ranked = ordered.filter(row => Object.values(row.ranks).some(n => n <= 20)).length
  const choose = (symbol: string) => {
    const next = new URLSearchParams(params)
    next.set('symbol', symbol)
    setParams(next, { replace: true })
  }
  return <section className="close-opportunities">
    <div className="close-line"><h1>全部台股策略命中</h1><Link to="/research?view=candidates">返回今日機會</Link><ScopePicker /></div>
    {coverage.error && <p role="alert">無法核對最新日線。<button onClick={() => void coverage.refetch()}>重試</button></p>}
    {data && <>
      <p>{data.as_of} · {data.selection_eligible} 檔可選，{data.matched} 檔符合至少一套條件。
        {hiddenCount > 0 && '個人排除 ' + hiddenCount + ' 檔。'} <Link to="/research?view=coverage">查看資料範圍 →</Link></p>
      <details className="close-explain"><summary>為什麼先看這幾檔？</summary>
        <p>上市普通股近 20 天的每日成交額都要達 1 億元，再依各規則檢查日線長度與進場條件。
          先看持股異動、已關注和新進排名的標的，再依符合規則數量與最佳名次排序。單選規則時依門檻超過幅度排序。</p>
        <p>逐日選股每套只取前 20 名。本頁也能查閱名次以外的股票，個人清單中有 {ranked} 檔在任一規則前 20 名。排名無法預測獲利機率。</p>
        <button disabled={refresh.isPending} onClick={() => refresh.mutate()}>{refresh.isPending ? '更新中…' : '更新盤後資料'}</button>
      </details>
      {incomplete && <p>部分異動或關注資訊尚未齊全，仍可查看符合條件的標的。
        <button type="button" className="close-text" disabled={refresh.isPending}
          onClick={() => refresh.mutate()}>{refresh.isPending ? '更新中…' : '重新整理'}</button></p>}
      {refresh.isError && <p role="alert">{message(refresh.error)}</p>}
      {data.warning && <p className="close-warn">{data.warning}</p>}
    </>}
    {loading ? <p role="status">整理今日機會…</p> : data && <>
      <div className="pick-filters">
        <input aria-label="搜尋台股策略命中" placeholder="名稱或代碼" value={term} onChange={e => { setTerm(e.target.value); setLimit(3) }} />
        <select aria-label="篩選規則" value={filter} onChange={e => { setFilter(e.target.value); setLimit(3) }}>
          <option value="">全部規則</option>
          {Object.entries(coverageRules).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select>
        <select aria-label="篩選產業" value={industry} onChange={e => { setIndustry(e.target.value); setLimit(3) }}>
          <option value="">全部產業</option>
          {industries.map(name => <option key={name}>{name}</option>)}
        </select>
        <small>目前條件 {matches.length} 檔 · 顯示 {list.length} 檔</small>
      </div>
      {!selected ? <p>目前篩選條件下沒有股票。<Link to="/research?view=industry">查看產業成分</Link></p> :
        <div className="close-split">
          <div>
            <div className="pick-list">
              {list.map(row => <button key={row.code} type="button" aria-pressed={row === selected}
                onClick={() => choose(row.code)}>
                <span><strong>{row.name}</strong><small>{row.code} {row.industry}</small></span>
                <span>{row.signals[filter || row.matched_strategies[0]].reason}
                  <small>{held.has(row.code) ? '持有 ' : watching.has(row.code) ? '已關注 ' : ''}
                    {updates.get(row.code)?.new_signal ? '新進前 20 名 · ' : ''}
                    {(filter ? [filter] : row.matched_strategies).map(key => coverageRules[key]).join(' · ')}</small></span>
                <strong><small>收盤</small>{row.close?.toLocaleString('zh-TW')}</strong>
              </button>)}
            </div>
            {matches.length > 3 && <div className="close-actions">
              <button className="close-text" onClick={() => setLimit(limit === 3 ? matches.length : 3)}>
                {limit === 3 ? '查看符合條件的全部 ' + matches.length + ' 檔 ↓' : '只看優先三檔 ↑'}</button></div>}
          </div>
          <aside key={selected.code} className="pick-reading">
            <div className="close-line"><h2>{selected.name} {selected.code}</h2><WatchButton code={selected.code} /></div>
            {updates.get(selected.code)?.update && <p>{updates.get(selected.code)?.update}</p>}
            {(filter ? [filter] : selected.matched_strategies).map(key => <div className="pick-rule" key={key}>
              <strong>{coverageRules[key]}</strong> <small>第 {selected.ranks[key]} ／ {data.matched_counts[key]} 檔</small>
              <p>{selected.signals[key].reason}</p>
              <RuleExit stock={selected} rule={key} />
            </div>)}
            <div className="close-actions">
              <Link className="close-cta" to={'/research?view=chart&owner=' + scope + '&symbol=' + selected.code + '&candidate_strategy=' + active}>個股判讀 →</Link>
              <Link to={'/research?view=revenue&symbol=' + selected.code}>基本面</Link>
              <Link to={'/research?view=disclosures&symbol=' + selected.code}>事件</Link>
            </div>
            {batch && <CompanyEvidence key={batch.batch_id + selected.code} code={selected.code} batch={batch} />}
          </aside>
        </div>}
    </>}
  </section>
}
