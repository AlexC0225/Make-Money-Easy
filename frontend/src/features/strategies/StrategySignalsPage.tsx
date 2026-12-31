import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ExecutionIdentityDetails } from '../trading/ExecutionIdentityDetails'

import { api } from '../../api'
import { fieldValidationMessage, isApiError } from '../../api/client'
import { Panel } from '../../shared/ui/Panel'
import { QueryStatus } from '../../shared/ui/QueryStatus'
import { DailyDataStatus } from '../market/DailyDataStatus'
import { CandidateResearch } from '../selection/CandidateResearch'
import { signalCategory as normalizeSignalTab, signalTabLabels } from './signals'
import { formatCurrency } from '../../shared/format'
import { getActiveUserId } from '../../shared/storage'
import { strategyReason } from './strategyReasons'
import type { StrategySignal } from '../../api/contracts'

const executionLabels: Record<string, string> = {
  APPLIED: '已成交', FILLED: '已成交', REJECTED: '已拒絕', FAILED: '失敗', SKIPPED: '已略過', BLOCKED: '已阻擋', PENDING: '處理中',
}

function signalBadge(signal: string) {
  return `signal-badge signal-badge--${signal.toLowerCase()}`
}

function formatDateTime(value?: string | null) {
  if (!value) {
    return '未記錄'
  }

  return new Date(value).toLocaleString('zh-TW', { hour12: false, timeZone: 'Asia/Taipei' })
}

function getIndustryLabel(industry?: string | null) {
  const normalized = industry?.trim()
  if (!normalized) {
    return '未分類'
  }
  return normalized
}

function SignalCard({ signal }: { signal: StrategySignal }) {
  const position = signal.portfolio_context?.position
  return <article className="signal-item signal-item--stacked">
    <div className="signal-item-copy">
      <div className="signal-item-head">
        <strong>{signal.strategy_name} / {signal.stock_code} {signal.stock_name}</strong>
        <span className="signal-industry-tag">{getIndustryLabel(signal.industry)}</span>
      </div>
      <p>策略理由：{strategyReason(signal.signal_reason)}</p>
      {normalizeSignalTab(signal) === 'UNKNOWN' ? <p className="error-text">未知訊號（{signal.signal}），不可作為交易建議。</p> : null}
      <p>策略版本 {signal.strategy_version}；{signal.analysis_context === 'after_close' ? '收盤分析' : '盤中訊號'}</p>
      <DailyDataStatus state={signal.data_readiness} />
      <div className="signal-meta">
        <span>分析時間 {formatDateTime(signal.created_at)}</span>
        <span>訊號日期 {formatDateTime(signal.signal_time)}</span>
      </div>
      <details><summary>分析批次</summary>{signal.analysis_batch_id}</details>
      {signal.scope === 'personal' ? <div className="info-card">
        <p>{position ? `分析時持倉：${position.quantity.toLocaleString('zh-TW')} 股；策略進場參考價 ${position.entry_price}。` : '分析時沒有此股票持倉。'}</p>
        <p>{signal.execution ? `執行結果：${executionLabels[signal.execution.status] ?? signal.execution.status}，${signal.execution.message}` : '執行結果：尚未要求模擬交易。'}</p>
        <ExecutionIdentityDetails identity={signal.execution_identity} />
      </div> : null}
    </div>
    <span className={signalBadge(normalizeSignalTab(signal))}>{signalTabLabels[normalizeSignalTab(signal)]}</span>
  </article>
}

export function StrategySignalsPage({ section = 'all' }: { section?: 'all' | 'personal' }) {
  const [, setParams] = useSearchParams()
  const activeUserId = getActiveUserId()
  const queryClient = useQueryClient()
  const [code, setCode] = useState('2330')
  const [strategyName, setStrategyName] = useState('sma200_trend')
  const tradesQuery = useQuery({
    queryKey: ['portfolio-trades', activeUserId],
    queryFn: () => api.getTrades(activeUserId!, 30),
    enabled: activeUserId !== null,
    staleTime: 30_000,
    retry: false,
  })

  const personalQuery = useQuery({
    queryKey: ['signals', 'personal', activeUserId],
    queryFn: () => api.listSignals({ scope: 'personal', latestOnly: true }),
    staleTime: 30_000, refetchInterval: 30_000, retry: false,
  })
  const catalogQuery = useQuery({ queryKey: ['strategy-catalog'], queryFn: api.listStrategies })
  const analyze = useMutation({
    mutationFn: (scope: 'market' | 'personal') => api.runStrategy({ scope, code: code.trim(), strategy_name: strategyName, execute_trade: false }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['signals'] })
    },
  })
  const marketAnalyze = useMutation({
    mutationFn: () => api.createCandidateBatch(strategyName, code.split(/[\s,，、]+/).filter(Boolean)),
    onSuccess: async (batch) => {
      setParams((current) => {
        const next = new URLSearchParams(current)
        next.set('candidate_batch', batch.id); next.set('candidate_strategy', batch.strategy_name)
        next.set('candidate_context', batch.analysis_context); next.delete('candidate_industry'); next.delete('candidate_offset')
        return next
      })
      await queryClient.invalidateQueries({ queryKey: ['candidate-batches'] })
      await queryClient.invalidateQueries({ queryKey: ['signals'] })
    },
  })
  const ordersQuery = useQuery({
    queryKey: ['portfolio-orders', activeUserId],
    queryFn: () => api.getOrders(activeUserId!),
    enabled: activeUserId !== null,
    staleTime: 30_000,
    refetchInterval: 30_000,
    retry: false,
  })
  const pendingAnalysis = marketAnalyze.isPending || analyze.isPending
  const fieldErrors: Record<string, string> = {}
  const analysisError = marketAnalyze.error ?? analyze.error
  if (isApiError(analysisError) && analysisError.status === 422 && Array.isArray(analysisError.detail)) {
    for (const error of analysisError.detail) {
      if (!Array.isArray(error.loc)) continue
      const field = String(error.loc[1])
      fieldErrors[field] = field === 'codes' && error.type === 'too_short'
        ? '請輸入至少一個股票代碼。'
        : field === 'codes' && error.type === 'too_long'
          ? `一次最多分析 ${error.ctx?.max_length ?? 200} 檔股票。`
          : fieldValidationMessage(error)
    }
  }
  const codesError = fieldErrors.codes ?? fieldErrors.code
  const resetAnalysisErrors = () => { marketAnalyze.reset(); analyze.reset() }

  return (
    <div className="page-grid">
      {section === 'all' ? <>
      <section className="hero-strip">
        <div>
          <p className="hero-kicker">策略觀察</p>
          <h2>最新策略訊號</h2>
          <p>
            市場股票候選共用相同分析；個人持倉行動只依你的部位與資金呈現。現有策略使用收盤資料，盤中成交報價不代表盤中訊號。
          </p>
        </div>
      </section>

      <Panel title="更新收盤分析" subtitle="研究股票">
        <div className="form-grid">
          <div><label htmlFor="signal-analysis-codes">分析股票</label>
            <input id="signal-analysis-codes" value={code} disabled={pendingAnalysis}
              aria-invalid={Boolean(codesError)} aria-describedby={codesError ? 'signal-analysis-codes-error' : undefined}
              onChange={(event) => { setCode(event.target.value); resetAnalysisErrors() }} />
            {codesError ? <p id="signal-analysis-codes-error" role="alert" className="error-text">{codesError}</p> : null}
          </div>
          <div><label htmlFor="signal-analysis-strategy">分析策略</label><select id="signal-analysis-strategy" value={strategyName} disabled={pendingAnalysis}
            aria-invalid={Boolean(fieldErrors.strategy_name)} aria-describedby={fieldErrors.strategy_name ? 'signal-analysis-strategy-error' : undefined}
            onChange={(event) => { setStrategyName(event.target.value); resetAnalysisErrors() }}>
            {catalogQuery.data?.map((strategy) => <option key={strategy.name} value={strategy.name}>{strategy.title} / v{strategy.version}</option>)}
          </select>{fieldErrors.strategy_name ? <p id="signal-analysis-strategy-error" role="alert" className="error-text">{fieldErrors.strategy_name}</p> : null}</div>
        </div>
        <QueryStatus query={catalogQuery} label="策略目錄" />
        <div className="inline-actions">
          <button type="button" className="primary-button" disabled={pendingAnalysis || !code.trim() || !catalogQuery.data} onClick={() => { resetAnalysisErrors(); marketAnalyze.mutate() }}>更新市場分析</button>
          <button type="button" className="secondary-button" disabled={pendingAnalysis || !code.trim() || /[\s,，、]/.test(code.trim()) || !catalogQuery.data} onClick={() => { resetAnalysisErrors(); analyze.mutate('personal') }}>更新個人行動</button>
        </div>
        <p className="muted-text">更新分析只產生研究結果；模擬交易仍由工作臺的計畫執行。</p>
        <p>市場分析可輸入多個代碼，以逗號分隔，最多 200 檔；個人行動一次分析一檔。</p>
        {marketAnalyze.isPending ? <p role="status">正在建立候選批次…</p> : null}
        {marketAnalyze.error ? <p role="alert">{marketAnalyze.error.message}</p> : null}
        {analyze.isPending ? <p role="status">正在分析…</p> : null}
        {analyze.error ? <p className="error-text">{analyze.error.message}</p> : null}
      </Panel>

      <CandidateResearch />
      </> : null}
      {section === 'personal' ? <details className="workspace-details"><summary>手動檢查個人持倉行動</summary>
        <div className="form-grid"><label>分析股票<input value={code} onChange={(event) => setCode(event.target.value)} /></label>
          <label>分析策略<select value={strategyName} onChange={(event) => setStrategyName(event.target.value)}>
            {catalogQuery.data?.map((strategy) => <option key={strategy.name} value={strategy.name}>{strategy.title}</option>)}
          </select></label></div>
        <button type="button" className="secondary-button" disabled={analyze.isPending || !code.trim() || /[\s,，、]/.test(code.trim())}
          onClick={() => analyze.mutate('personal')}>更新個人行動</button>
        {analyze.error ? <p role="alert">{analyze.error.message}</p> : null}
      </details> : null}
      <div className="dashboard-columns dashboard-columns--wide">
        <Panel title="個人持倉行動" subtitle="只有你可見">
          <QueryStatus query={personalQuery} label="個人持倉行動" />
          <div className="signal-list signal-list--scrollable">
            {personalQuery.data?.map((signal) => <SignalCard key={signal.id} signal={signal} />)}
            {personalQuery.data?.length === 0 ? <p>尚無你的個人持倉行動，請更新分析或執行已啟用計畫。</p> : null}
          </div>
        </Panel>

        <Panel title="模擬委託與拒單" subtitle="Paper Orders">
          {activeUserId !== null ? <QueryStatus query={ordersQuery} label="委託紀錄" /> : <p>請先登入工作區。</p>}
          {ordersQuery.data?.length ? <div className="table-wrap"><table className="data-table">
            <thead><tr><th>建立時間</th><th>股票</th><th>方向</th><th>委託股數</th><th>狀態</th><th>成交股數</th><th>拒單原因</th></tr></thead>
            <tbody>{ordersQuery.data.map((order) => <tr key={order.id}>
              <td>{formatDateTime(order.created_at)}</td><td>{order.stock_code} {order.stock_name}</td>
              <td>{order.side === 'BUY' ? '買入' : '賣出'}</td><td>{order.quantity}</td>
              <td>{executionLabels[order.status] ?? order.status}</td><td>{order.filled_quantity}</td>
              <td>{order.rejection_reason ?? '—'}</td>
            </tr>)}</tbody>
          </table></div> : ordersQuery.data?.length === 0 ? <p>尚無模擬委託。</p> : null}
        </Panel>

        <Panel title="近期模擬成交" subtitle="成交紀錄">
          {activeUserId !== null ? <QueryStatus query={tradesQuery} label="成交紀錄" /> : null}
          {activeUserId === null ? (
            <div className="empty-card">請先登入工作區以查看模擬成交。</div>
          ) : tradesQuery.data && tradesQuery.data.length > 0 ? (
            <div className="table-wrap table-wrap--scroll-y">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>成交時間</th>
                    <th>股票</th>
                    <th>方向</th>
                    <th>價格</th>
                    <th>股數</th>
                    <th>手續費</th>
                    <th>交易稅</th>
                  </tr>
                </thead>
                <tbody>
                  {tradesQuery.data.map((trade) => (
                    <tr key={trade.id}>
                      <td>{formatDateTime(trade.executed_at)}</td>
                      <td>
                        {trade.stock_code} {trade.stock_name}
                      </td>
                      <td>
                        <span className={`signal-badge ${trade.side === 'BUY' ? 'signal-badge--buy' : 'signal-badge--sell'}`}>
                          {trade.side === 'BUY' ? '買入' : trade.side === 'SELL' ? '賣出' : '未知'}
                        </span>
                      </td>
                      <td>{trade.fill_price.toLocaleString('zh-TW', { maximumFractionDigits: 2 })}</td>
                      <td>{trade.fill_quantity.toLocaleString('zh-TW')}</td>
                      <td>{formatCurrency(trade.fee)}</td>
                      <td>{formatCurrency(trade.tax)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : tradesQuery.data?.length === 0 ? (
            <div className="empty-card">目前沒有模擬成交紀錄。</div>
          ) : null}
        </Panel>
      </div>
    </div>
  )
}
