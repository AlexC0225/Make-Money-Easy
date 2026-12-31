import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../../api'
import { jobTime } from '../../shared/jobStatus'
import { strategyReason } from '../strategies/strategyReasons'
import { useSession } from '../../shared/session/session'
import type { CandidateBatchSummary, CandidateResult, ResearchCondition } from '../../api/contracts'
import { Panel } from '../../shared/ui/Panel'
import { QueryStatus } from '../../shared/ui/QueryStatus'
import { DailyDataStatus } from '../market/DailyDataStatus'
import { ResearchDataTiming } from './ResearchDataTiming'
import { batchTimingLabel } from './researchTiming'
import { IntradayResearch } from '../intraday/IntradayResearch'
import { RecordDecision } from '../trading/TradeJournal'
import { StrategyEvidence } from '../strategies/StrategyEvidence'
import { researchStrategy, withResearchStrategy } from '../strategies/researchStrategy'

const resultLabels = { candidate: '入選候選', excluded: '未入選', blocked: '資料未就緒', failed: '評估失敗' }

function knownSignal(signal: string | null) {
  return signal === null || ['BUY', 'SELL', 'HOLD', 'BLOCKED'].includes(signal)
}

function conditionValue(value: number | boolean, unit: string) {
  if (typeof value === 'boolean') return value ? '成立' : '不成立'
  return unit === '比例' ? `${(value * 100).toLocaleString('zh-TW', { maximumFractionDigits: 4 })}%`
    : value.toLocaleString('zh-TW', { maximumFractionDigits: 6 })
}

function Conditions({ rows }: { rows: ResearchCondition[] }) {
  return <div className="table-wrap"><table className="data-table">
    <thead><tr><th>入選條件</th><th>實際值</th><th>比較</th><th>門檻</th><th>結果</th></tr></thead>
    <tbody>{rows.map((row) => <tr key={row.key}>
      <td>{row.label}</td><td>{conditionValue(row.value, row.unit)} {row.unit === '比例' ? '' : row.unit}</td>
      <td>{row.comparison}</td><td>{conditionValue(row.threshold, row.unit)}</td><td>{row.passed ? '符合' : '未符合'}</td>
    </tr>)}</tbody>
  </table></div>
}

function Ranking({ result, policy }: { result: CandidateResult; policy: CandidateBatchSummary['ranking_policy'] }) {
  const ranking = result.ranking
  if (result.status !== 'candidate' || result.signal !== 'BUY') return <p>此結果不提供候選分數。</p>
  if (!policy || !ranking) return <p>此舊批次未保存評分，請重新分析以建立新版排序。</p>
  if (ranking.status !== 'ranked' || ranking.score === null || ranking.rank === null) {
    return <p>{ranking.reason ?? '此候選尚無可用評分。'}</p>
  }
  const score = (value: number) => value.toLocaleString('zh-TW', { maximumFractionDigits: policy.score_decimals })
  return <>
    <p>批次第 {ranking.rank} 名 · 條件符合分數 {score(ranking.score)} 分</p>
    <details><summary>檢視評分組成</summary>
      <p>規則版本：{policy.version}</p>
      <p>{policy.formula}</p>
      <p>總分保留 {policy.score_decimals} 位小數；同分依股票代碼遞增。</p>
      <p>僅對原策略已入選候選評分；未列入評分的條件仍須符合原策略門檻。</p>
      <div className="table-wrap"><table className="data-table">
        <thead><tr><th>評分條件</th><th>實際值</th><th>比較</th><th>門檻</th><th>分項分數</th><th>權重</th><th>總分貢獻</th></tr></thead>
        <tbody>{ranking.components.map((item) => <tr key={item.key}>
          <td>{item.label}</td><td>{conditionValue(item.value, item.unit)}</td><td>{item.comparison}</td>
          <td>{conditionValue(item.threshold, item.unit)}</td><td>{score(item.points)}</td>
          <td>{score(item.weight * 100)}%</td><td>{score(item.contribution)}</td>
        </tr>)}</tbody>
      </table></div>
    </details>
  </>
}

export function CandidateResearch({ integrated = false, focusedCode }: { integrated?: boolean; focusedCode?: string }) {
  const { user, localPersonalMode } = useSession()
  const queryClient = useQueryClient()
  const [params, setParams] = useSearchParams()
  const [showAll, setShowAll] = useState(false)
  const strategyName = researchStrategy(params, integrated)
  const context = params.get('candidate_context') === 'intraday' ? 'intraday' : 'after_close'
  const industry = params.get('candidate_industry') ?? ''
  const offset = Math.max(0, Number(params.get('candidate_offset')) || 0)
  const catalog = useQuery({ queryKey: ['strategy-catalog'], queryFn: api.listStrategies })
  const list = useQuery({ queryKey: ['candidate-batches', strategyName, context, offset],
    queryFn: () => api.listCandidateBatches(strategyName, context, offset), staleTime: 30_000, retry: false })
  const batchId = params.get('candidate_batch') ?? list.data?.[0]?.id
  const detail = useQuery({ queryKey: ['candidate-batch', batchId], queryFn: () => api.getCandidateBatch(batchId!),
    enabled: Boolean(batchId), staleTime: 30_000, refetchInterval: 30_000, retry: false })
  const watchlist = useQuery({ queryKey: ['watchlist', user?.id], queryFn: () => api.getWatchlist(user!.id), enabled: Boolean(user) })
  const exclusions = useQuery({ queryKey: ['research-exclusions', user?.id], queryFn: api.getResearchExclusions, enabled: integrated && Boolean(user), retry: false })
  const exclude = useMutation({ mutationFn: api.excludeResearchStock, onSuccess: async () => {
    await queryClient.invalidateQueries({ queryKey: ['research-exclusions', user?.id] })
    await queryClient.invalidateQueries({ queryKey: ['sync-targets'] })
    await queryClient.invalidateQueries({ queryKey: ['backtest-default-targets'] })
  } })
  const generate = useMutation({ mutationFn: () => api.createCandidateBatch(strategyName), onSuccess: async (result) => {
    setParams((current) => {
      const next = new URLSearchParams(current)
      next.set('candidate_strategy', strategyName)
      next.set('candidate_batch', result.id)
      next.delete('candidate_offset')
      next.delete('job')
      return next
    })
    await queryClient.invalidateQueries({ queryKey: ['candidate-batches'] })
    await queryClient.invalidateQueries({ queryKey: ['sync-targets'] })
  } })
  const add = useMutation({ mutationFn: (code: string) => api.addWatchlist(user!.id, code),
    onSuccess: async () => { await queryClient.invalidateQueries({ queryKey: ['watchlist', user?.id] }) } })
  function select(key: string, value: string, clearBatch = false) {
    if (clearBatch) setShowAll(false)
    setParams((current) => {
      const next = clearBatch ? withResearchStrategy(current, strategyName) : new URLSearchParams(current)
      if (key === 'candidate_batch') {
        next.set('candidate_strategy', strategyName)
        next.delete('job')
      }
      if (value) next.set(key, value); else next.delete(key)
      return next
    })
  }
  function changePage(nextOffset: number) {
    setParams((current) => {
      const next = new URLSearchParams(current)
      next.delete('candidate_batch'); next.delete('candidate_industry'); next.set('candidate_offset', String(nextOffset))
      return next
    })
  }
  const batch = detail.data
  const candidateCount = batch?.results.filter((row) => row.status === 'candidate' && row.signal === 'BUY').length ?? 0
  const qualified = batch?.results.filter(row => row.qualification?.eligible && row.signal === 'BUY') ?? []
  const highest = qualified[0]?.ranking?.score
  const tied = highest == null ? 0 : qualified.filter(row => row.ranking?.score === highest).length
  const shortlistCount = batch?.shortlist ? `${batch.shortlist.codes.length} 檔` : '未知（舊批次未保存）'
  const matches = batch?.strategy_name === strategyName && batch.analysis_context === context
  const industries = [...new Set(batch?.results.map((row) => row.industry?.trim() || '未分類') ?? [])].sort()
  const rows = batch?.results.filter((row) => (!industry || (row.industry?.trim() || '未分類') === industry)
    && (!focusedCode || row.stock_code === focusedCode)
    && (!integrated || (exclusions.isSuccess && !exclusions.data.includes(row.stock_code)
      && (showAll || batch.shortlist?.codes.includes(row.stock_code))))) ?? []
  const refresh = <button type="button" className="primary-button" disabled={generate.isPending || context !== 'after_close' || !catalog.data}
    onClick={() => generate.mutate()}>{generate.isPending ? '正在篩選…' : '更新精選清單'}</button>
  return <Panel title={integrated ? '精選股票' : '市場股票候選'} subtitle="共同研究" action={integrated && refresh}>
    {integrated ? <>
      {!localPersonalMode && !focusedCode && <div className="setup-choices" aria-label="依交易理由研究">
        {[
          ['sma200_trend', '200 日均線趨勢', '收盤高於 200 日均線'],
          ['donchian_20_10', '唐奇安通道突破', '突破前 20 日最高價'],
          ['momentum_12_1', '12−1 個月動能', '略過最近一個月，檢查較長期報酬'],
        ].map(([id, title, description]) => <button key={id} type="button" aria-pressed={strategyName === id}
          disabled={generate.isPending} onClick={() => select('candidate_strategy', id, true)}>
          <strong>{title}</strong><span>{description}</span>
        </button>)}
      </div>}
      {!focusedCode && context === 'after_close' && <StrategyEvidence strategy={strategyName} />}
      <details><summary>精選資格與資料範圍</summary>
        <p>上市股票、不限產業；最近 20 個交易日每日成交額至少 1 億元，資料完整且符合策略條件，每策略最多 20 檔。</p>
        <p>自選不免除資格，資料過期時可查看歷史研究。</p>
      </details>
      {(exclusions.isPending || exclusions.error) && <QueryStatus query={exclusions} label="個人排除" />}
      {catalog.error && <QueryStatus query={catalog} label="候選策略" />}
      {generate.error ? <p role="alert">{generate.error.message}</p> : null}
      {exclude.error ? <p role="alert">{exclude.error.message}</p> : null}
    </> : null}
    <div className={integrated ? 'form-grid desk-filters' : 'form-grid'}>
      <label>候選策略<select aria-label="候選策略" value={strategyName} disabled={generate.isPending} onChange={(event) => select('candidate_strategy', event.target.value, true)}>
        {catalog.data?.map((strategy) => <option key={strategy.name} value={strategy.name}>{strategy.title}</option>)}
      </select></label>
      {(!localPersonalMode || context === 'intraday') && <label>分析情境<select aria-label="分析情境" value={context} disabled={generate.isPending} onChange={(event) => select('candidate_context', event.target.value, true)}>
        <option value="after_close">收盤分析</option><option value="intraday">盤中觀察</option>
      </select></label>}
      <label>產業<select aria-label="產業" value={industry} onChange={(event) => select('candidate_industry', event.target.value)}>
        <option value="">全部產業</option>
        {industry && !industries.includes(industry) ? <option value={industry}>{industry}（此批次無此產業）</option> : null}
        {industries.map((name) => <option key={name}>{name}</option>)}
      </select></label>
    </div>
    {(!integrated || list.isPending || list.error) && <QueryStatus query={list} label="候選批次" />}
    {context === 'intraday' ? <p>現有策略使用日線，尚無盤中研究能力；不以收盤結果代替盤中訊號。</p> : null}
    {context === 'intraday' ? <IntradayResearch /> : null}
    {list.data?.length === 0 && !integrated && <p>目前沒有符合策略與情境的候選批次，請更新市場分析。</p>}
    {list.data?.length === 0 && integrated && !batchId && context === 'after_close' && <p>尚無這套策略的精選紀錄。請更新精選清單。</p>}
    {list.data?.length && (!integrated || list.data.length > 1 || batchId !== list.data[0].id || offset > 0) ? <label>研究批次<select aria-label="研究批次" value={batchId ?? ''} onChange={(event) => select('candidate_batch', event.target.value)}>
      {!list.data.some((item) => item.id === batchId) && batch ? <option value={batch.id}>{jobTime(batch.generated_at)} · v{batch.strategy_version}</option> : null}
      {list.data.map((item) => <option key={item.id} value={item.id}>{jobTime(item.generated_at)} · v{item.strategy_version} · {item.universe.codes.length} 檔 · {batchTimingLabel(item)}</option>)}
    </select></label> : null}
    {(!integrated || offset > 0 || (list.data?.length ?? 0) >= 20) && <div className="inline-actions">
      <button className="ghost-button" disabled={offset === 0} onClick={() => changePage(Math.max(0, offset - 20))}>較新批次</button>
      <button className="ghost-button" disabled={!list.data || list.data.length < 20} onClick={() => changePage(offset + 20)}>較早批次</button>
    </div>}
    {batchId && (!integrated || detail.isPending || detail.error) ? <QueryStatus query={detail} label="候選詳情" /> : null}
    {batch && matches ? <section className="candidate-results" aria-label="候選批次詳情">
      <div className={integrated ? 'desk-asof' : ''}>
        <h3>{batch.strategy_title} · 版本 {batch.strategy_version} · {context === 'after_close' ? '收盤分析' : '盤中訊號'}</h3>
        <p>產生時間：{jobTime(batch.generated_at)}</p>
      </div>
      {integrated && !focusedCode && <div className="desk-metrics">
        <div><span>有確認日線</span><strong>{batch.results.filter(row => row.data_readiness?.ready).length} / {batch.results.length}</strong><small>本批次評估範圍</small></div>
        <div><span>通過資格與買進條件</span><strong>{batch.shortlist?.qualified_candidates ?? '未知'}</strong><small>尚未套用名額限制</small></div>
        <div><span>原始精選</span><strong>{shortlistCount}</strong><small>排除個股後不遞補</small></div>
      </div>}
      {integrated && tied > 1 && <p className="desk-warning">最高分有 {tied} 檔並列。這些股票只依代碼排序，名次不表示哪檔較有優勢。</p>}
      {integrated ? <details><summary>評估範圍與未入選原因</summary>
        <p>評估 {batch.universe.codes.length} 檔；保存的精選 {shortlistCount}。個人排除不回填名額。</p>
        <button type="button" onClick={() => setShowAll((current) => !current)}>{showAll ? '只看精選' : '檢視全部評估結果'}</button>
      </details> : <p>評估範圍：{batch.universe.codes.join('、')}</p>}
      <details open={!integrated}><summary>批次、排序與資料版本</summary>
      <p>{batch.universe.notice}</p>
      <p>本批次共 {batch.results.length} 檔；成功評估 {batch.results.filter((row) => ['BUY', 'SELL', 'HOLD'].includes(row.signal ?? '')).length} 檔；{integrated ? `策略條件符合 ${candidateCount} 檔；原始精選 ${shortlistCount}。` : `入選 ${candidateCount} 檔。`}</p>
      {batch.ranking_policy ? <>
        <p>{batch.ranking_policy.notice}</p>
        <p>已評分候選依保存分數遞減，同分依股票代碼遞增；其餘結果按代碼顯示。篩選保留原批次名次。</p>
      </> : <p>此舊批次未保存排序規則，保留原始順序。</p>}
      <p>批次：{batch.id}</p><p>資料版本：{batch.data_version}</p></details>
      {rows.length === 0 && (!integrated || industry) ? <p>此批次沒有符合產業篩選的股票。</p> : null}
      {integrated && !batch.shortlist ? <p>舊批次未保存精選規則與數量，請更新精選；原研究仍可展開評估範圍查看。</p> : null}
      {integrated && batch.shortlist && rows.length === 0 && exclusions.isSuccess ? <p>目前沒有候選；可能未符合資格、資料尚未就緒，或已被你排除。可檢視未入選原因或到設定補齊資料。</p> : null}
      {rows.map((row) => <article key={row.stock_code} aria-label={`股票 ${row.stock_code} 研究詳情`} className="signal-item signal-item--stacked">
        <h3>{row.stock_code} {row.stock_name ?? '未同步股票'} · {integrated && row.qualification?.eligible === false ? '未通過精選資格' : knownSignal(row.signal) ? resultLabels[row.status] ?? '未知結果' : '未知結果'}</h3>
        {!knownSignal(row.signal) ? <p role="alert">未知訊號（{row.signal}），不可作為交易建議。</p> : null}
        <p>{row.industry || '未分類'}</p>
        <p>策略理由：{strategyReason(row.reason)}</p>
        {integrated ? <p>條件符合分數：{row.ranking?.score?.toFixed(2) ?? '未評分'} · 資料截至 {row.data_readiness?.latest_data_date ?? '未知'}</p> : null}
        <p>{batch.current_validity?.[row.stock_code]?.reason ?? '尚未確認此批次目前是否適用。'}</p>
        <details open={!integrated || focusedCode === row.stock_code}><summary>查看完整研究證據</summary>
        {integrated && row.qualification ? <p>精選資格：{row.qualification.reason}</p> : null}
        <ResearchDataTiming timing={batch.data_timing?.[row.stock_code]} />
        <Ranking result={row} policy={batch.ranking_policy} />
        {row.data_readiness ? <>
          <p>資料日期：{row.data_readiness.latest_data_date ?? '未記錄'}</p>
          <DailyDataStatus state={row.data_readiness} />
        </> : null}
        {row.evidence ? <details><summary>檢視條件與風險</summary>
          <p>顯示值經四捨五入，條件判斷使用保存的原始精度。</p>
          <Conditions rows={row.evidence.conditions} />
          {typeof row.indicators.best_four_point_buy_reason === 'string' ? <p>四大買賣點依據：{row.indicators.best_four_point_buy_reason}</p> : null}
          <p>失效條件：{row.evidence.invalidation}</p>
          <ul>{row.evidence.risks.map((risk) => <li key={risk}>{risk}</li>)}</ul>
          <ul>{row.evidence.limitations.map((limit) => <li key={limit}>{limit}</li>)}</ul>
        </details> : <p>本次未完成指標評估，不提供推估數值。</p>}
        </details>
        {row.stock_name ? <div className="inline-actions">
          <button type="button" disabled={!user || add.isPending || watchlist.data?.some((item) => item.code === row.stock_code)} onClick={() => add.mutate(row.stock_code)}>
            {watchlist.data?.some((item) => item.code === row.stock_code) ? '已在我的自選股' : '加入我的自選股'}
          </button>
          <Link to={integrated ? `/research?view=chart&symbol=${encodeURIComponent(row.stock_code)}&candidate_batch=${encodeURIComponent(batch.id)}&candidate_code=${encodeURIComponent(row.stock_code)}&candidate_strategy=${encodeURIComponent(batch.strategy_name)}` : `/dashboard?symbol=${encodeURIComponent(row.stock_code)}`}>查看行情</Link>
          <Link to={`${integrated ? `/research?view=backtest&symbol=${encodeURIComponent(row.stock_code)}&` : '/backtests?'}candidate_batch=${encodeURIComponent(batch.id)}&candidate_code=${encodeURIComponent(row.stock_code)}&candidate_strategy=${encodeURIComponent(batch.strategy_name)}`}>以此條件回測</Link>
          {integrated ? <button type="button" disabled={exclude.isPending} onClick={() => exclude.mutate(row.stock_code)}>不再參考此股</button> : null}
        </div> : null}
        {add.error && add.variables === row.stock_code ? <p role="alert">{add.error.message}</p> : null}
        {integrated && batch.shortlist?.codes.includes(row.stock_code) &&
          <RecordDecision key={batch.id} code={row.stock_code} batch={batch.id} />}
      </article>)}
    </section> : batch && !matches ? <p>此批次的策略或情境與篩選不同，請重新選擇批次。</p> : null}
  </Panel>
}
