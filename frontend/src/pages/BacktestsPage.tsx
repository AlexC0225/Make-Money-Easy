import { BacktestPerformanceReport } from '../components/BacktestPerformanceReport'
import { BacktestBenchmark } from '../components/BacktestBenchmark'
import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'

import { api } from '../api'
import { isApiError } from '../api/client'
import { BacktestExperimentDetails } from '../components/BacktestExperimentDetails'
import { CandidateBacktestSource } from '../components/CandidateBacktestSource'
import { BacktestDataPreflight } from '../components/BacktestDataPreflight'
import { BacktestJobDetails, BacktestJobs } from '../components/BacktestJobs'
import { BacktestEquityChart } from '../components/BacktestEquityChart'
import { BacktestPriceChart } from '../components/BacktestPriceChart'
import { ExecutionPolicyDetails } from '../components/ExecutionPolicyDetails'
import { executionTimingLabel } from '../lib/backtest'
import { backtestSubmissionIntent, startNewBacktestSubmission, submitWithIdentity } from '../lib/backtestSubmission'
import { Panel } from '../components/Panel'
import { QueryStatus } from '../components/QueryStatus'
import { clsx, formatCurrency, formatPercent } from '../lib/format'
import { getActiveUserId, getBacktestStrategy, setBacktestStrategy } from '../lib/storage'
import type { BacktestResult, BacktestRunPayload, BacktestTrade, CandidateBacktestContext } from '../types/api'

function describeStrategy(strategyName?: string) {
  switch (strategyName) {
    case 'hybrid_tw_strategy':
      return '用 MA20、MA60 與 Best Four Point 條件判斷趨勢切入與出場。'
    case 'connors_rsi2_long':
      return '用 SMA200 與 RSI(2) 尋找超跌反彈，偏向短波段操作。'
    case 'tw_momentum_breakout_long':
      return '用趨勢、突破、量能與 RSI 一起確認強勢動能進場。'
    default:
      return '依策略條件在指定區間內重建交易，評估報酬、回撤與持倉表現。'
  }
}

function toDateInputValue(input: Date) {
  const year = input.getFullYear()
  const month = String(input.getMonth() + 1).padStart(2, '0')
  const day = String(input.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

function createInitialBacktestForm(source?: CandidateBacktestContext): BacktestRunPayload {
  const today = new Date()
  const start = new Date(today.getFullYear() - 1, today.getMonth(), today.getDate())

  return {
    ...(source ? { source_candidate_batch_id: source.batch_id } : {}),
    code: source?.stock_code ?? '',
    strategy_name: source?.strategy?.name ?? getBacktestStrategy() ?? 'hybrid_tw_strategy',
    start_date: source?.available_start ?? toDateInputValue(start),
    end_date: source?.available_end ?? toDateInputValue(today),
    initial_cash: 1_000_000,
    position_sizing_mode: 'fixed_shares',
    lot_size: 1000,
    cash_allocation_pct: 10,
    max_open_positions: 20,
  }
}

function summarizeTarget(result: BacktestResult) {
  if (!result.is_portfolio) {
    return `${result.stock_code} ${result.stock_name}`
  }

  const preview = result.portfolio_codes.slice(0, 4).join(', ')
  const extra = result.portfolio_codes.length > 4 ? ` +${result.portfolio_codes.length - 4}` : ''
  return `投組 / ${preview}${extra}`
}

export function BacktestsPage() {
  const [search] = useSearchParams()
  const batchId = search.get('candidate_batch')
  const code = search.get('candidate_code')
  const source = useQuery({ queryKey: ['candidate-backtest-context', batchId, code],
    queryFn: () => api.getCandidateBacktestContext(batchId!, code!), enabled: !!batchId && !!code, retry: false })
  if (batchId !== null) {
    if (!batchId || !code) return <div className="info-card"><p role="alert">候選來源缺少批次或股票代碼。</p><Link to="/signals">返回股票研究</Link></div>
    return <div className="page-grid">
      <QueryStatus query={source} label="候選回測條件" />
      {source.data ? source.data.unavailable_reason || !source.data.strategy
        ? <CandidateBacktestSource source={source.data} />
        : <BacktestWorkspace key={`${batchId}:${code}`} candidateSource={source.data} /> : null}
    </div>
  }
  return <BacktestWorkspace key="general" />
}

function BacktestWorkspace({ candidateSource }: { candidateSource?: CandidateBacktestContext }) {
  const [comparisonIds, setComparisonIds] = useState<number[]>([])
  const activeUserId = getActiveUserId()
  const queryClient = useQueryClient()
  const [form, setForm] = useState<BacktestRunPayload>(() => createInitialBacktestForm(candidateSource))
  const navigate = useNavigate()
  const { resultId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const selectedJobId = searchParams.get('job')
  const selectedJobQuery = useQuery({
    queryKey: ['backtest-job', activeUserId, selectedJobId],
    queryFn: () => api.getBacktestJob(selectedJobId!), enabled: selectedJobId !== null,
    refetchInterval: (query) => query.state.data?.status === 'succeeded' || query.state.data?.status === 'failed' ? false : 1000,
    staleTime: 1000, retry: false,
  })
  const selectedBacktestId = resultId && /^\d+$/.test(resultId) && Number(resultId) > 0
    ? Number(resultId) : selectedJobQuery.data?.result_id ?? null
  const beforeId = Number(searchParams.get('before_id')) || undefined
  const pageSize = 12
  function changeHistoryPage(cursor?: number) {
    setSearchParams((current) => {
      const next = new URLSearchParams(current)
      if (cursor) next.set('before_id', String(cursor))
      else next.delete('before_id')
      return next
    })
  }

  const strategyCatalogQuery = useQuery({
    queryKey: ['strategy-catalog'],
    queryFn: api.listStrategies,
  })

  const defaultTargetsQuery = useQuery({
    queryKey: ['backtest-default-targets', activeUserId],
    queryFn: () => api.getSyncTargets(activeUserId ?? undefined),
    staleTime: 60_000,
    retry: false,
  })

  const selectedStrategyName = candidateSource?.strategy?.name ?? (strategyCatalogQuery.data?.some((strategy) => strategy.name === form.strategy_name)
    ? form.strategy_name
    : strategyCatalogQuery.data?.[0]?.name ?? form.strategy_name)

  const preflightPayload = { ...form, strategy_name: selectedStrategyName, user_id: activeUserId ?? undefined }
  const preflightMutation = useMutation({ mutationFn: api.preflightBacktest })
  const preflightMatchesForm = JSON.stringify(preflightMutation.variables) === JSON.stringify(preflightPayload)
  const preflightReport = preflightMatchesForm ? preflightMutation.data : undefined
  const preflightError = isApiError(preflightMutation.error) && typeof preflightMutation.error.detail === 'string'
    ? preflightMutation.error.detail : preflightMutation.error?.message

  const runBacktestMutation = useMutation({
    mutationFn: (payload: BacktestRunPayload) => {
      const request = { ...payload, user_id: activeUserId ?? undefined }
      return submitWithIdentity(activeUserId, backtestSubmissionIntent(request), (key) => api.submitBacktestJob(request, key))
    },
    onSuccess: async (job) => {
      setBacktestStrategy(job.request.strategy_name)
      const current = new URLSearchParams(window.location.search)
      if (!candidateSource || (current.get('candidate_batch') === candidateSource.batch_id && current.get('candidate_code') === candidateSource.stock_code)) {
        navigate(`/backtests?job=${job.id}`)
      }
      await queryClient.invalidateQueries({ queryKey: ['backtest-jobs', activeUserId] })
    },
  })

  const retryJobMutation = useMutation({
    mutationFn: (jobId: string) => submitWithIdentity(activeUserId, 'retry:' + jobId, (key) => api.retryBacktestJob(jobId, key)),
    onSuccess: async (job, sourceId) => {
      if (selectedJobId === sourceId) navigate(`/backtests?job=${job.id}`)
      await queryClient.invalidateQueries({ queryKey: ['backtest-jobs', activeUserId] })
    },
  })
  const retryJobError = retryJobMutation.variables !== selectedJobId ? undefined
    : isApiError(retryJobMutation.error) && typeof retryJobMutation.error.detail === 'string'
      ? retryJobMutation.error.detail : retryJobMutation.error?.message

  const backtestsQuery = useQuery({
    queryKey: ['backtests', activeUserId, beforeId, selectedJobQuery.data?.result_id],
    queryFn: () => api.listBacktests(pageSize + 1, beforeId),
    staleTime: 60_000,
    retry: false,
  })

  const selectedStrategyMeta = strategyCatalogQuery.data?.find((item) => item.name === selectedStrategyName)
  const selectedResultQuery = useQuery({
    queryKey: ['backtest-detail', activeUserId, selectedBacktestId],
    queryFn: () => api.getBacktest(selectedBacktestId!),
    enabled: selectedBacktestId !== null,
    retry: false,
  })
  const highlightedResult = selectedResultQuery.data ?? null
  const rerunMutation = useMutation({
    mutationFn: api.rerunBacktest,
    onMutate: () => window.location.href,
    onSuccess: async (result, _sourceId, originUrl) => {
      // The URL can change before React commits the newly selected result.
      if (window.location.href === originUrl) navigate(`/backtests/${result.id}`)
      await queryClient.invalidateQueries({ queryKey: ['backtests', activeUserId] })
    },
  })
  const rerunError = rerunMutation.variables !== selectedBacktestId ? undefined
    : isApiError(rerunMutation.error) && typeof rerunMutation.error.detail === 'string'
      ? rerunMutation.error.detail : rerunMutation.error?.message
  const pageResults = (backtestsQuery.data ?? []).slice(0, pageSize)

  const highlightedHistoryQuery = useQuery({
    queryKey: [
      'backtest-history',
      activeUserId,
      highlightedResult?.id,
      highlightedResult?.stock_code,
      highlightedResult?.start_date,
      highlightedResult?.end_date,
    ],
    queryFn: async () => {
      const result = highlightedResult!
      const snapshot = await api.getBacktestSnapshot(result.id)
      return { prices: snapshot.market[result.stock_code].prices.filter((bar) => bar.trade_date >= result.start_date && bar.trade_date <= result.end_date) }
    },
    enabled: highlightedResult !== null && !highlightedResult.is_portfolio && highlightedResult.experiment !== null,
    staleTime: 60_000,
    retry: false,
  })

  const trades: BacktestTrade[] = highlightedResult ? [...highlightedResult.result.trades].reverse() : []
  const skippedOrders = highlightedResult?.result.skipped_orders
  const targetSummary = highlightedResult ? summarizeTarget(highlightedResult) : ''
  const defaultPoolCodes = Array.from(
    new Set([
      ...(defaultTargetsQuery.data?.watchlist_codes ?? []),
      ...(defaultTargetsQuery.data?.tradable_pool_codes ?? defaultTargetsQuery.data?.default_pool_codes ?? []),
    ]),
  )
  const defaultPoolPreview = defaultPoolCodes.slice(0, 8).join(', ')

  return (
    <div className="page-grid">
      <section className="hero-strip">
        <div>
          <p className="hero-kicker">Backtest Lab</p>
          <h2>回測分析</h2>
          <p>這一頁只專注在回測設定、績效摘要、圖表與回測紀錄，避免和即時策略訊號混在一起。</p>
        </div>
      </section>

      <div className="backtest-layout">
        <Panel title="回測設定" subtitle="Manual Backtest">
          <div className="stack-form">
            {candidateSource ? <CandidateBacktestSource source={candidateSource} /> : null}
            <div className="backtest-form-grid">
              <label>
                股票代碼 / 投資清單
                <textarea
                  disabled={!!candidateSource}
                  rows={3}
                  value={form.code}
                  onChange={(event) => setForm((current) => ({ ...current, code: event.target.value }))}
                  placeholder="例如 2330, 2317, 2454；留空時會使用系統預設清單"
                />
              </label>

              <label>
                回測策略
                <select
                  disabled={!!candidateSource}
                  aria-label="回測策略"
                  value={selectedStrategyName}
                  onChange={(event) => {
                    const nextStrategy = event.target.value
                    setForm((current) => ({ ...current, strategy_name: nextStrategy }))
                    setBacktestStrategy(nextStrategy)
                  }}
                >
                  {(candidateSource?.strategy ? [candidateSource.strategy] : strategyCatalogQuery.data ?? []).map((strategy) => (
                    <option key={strategy.name} value={strategy.name}>
                      {strategy.title}
                    </option>
                  ))}
                </select>
              </label>

              <label>
                開始日期
                <input
                  type="date"
                  value={form.start_date}
                  onChange={(event) => setForm((current) => ({ ...current, start_date: event.target.value }))}
                />
              </label>

              <label>
                結束日期
                <input
                  type="date"
                  value={form.end_date}
                  onChange={(event) => setForm((current) => ({ ...current, end_date: event.target.value }))}
                />
              </label>

              <label>
                初始資金
                <input
                  type="number"
                  min={1}
                  value={form.initial_cash}
                  onWheel={(event) => event.currentTarget.blur()}
                  onChange={(event) => setForm((current) => ({ ...current, initial_cash: Number(event.target.value) }))}
                />
              </label>

              <label>
                部位 sizing
                <select
                  value={form.position_sizing_mode}
                  onChange={(event) =>
                    setForm((current) => ({
                      ...current,
                      position_sizing_mode: event.target.value as 'fixed_shares' | 'cash_percent',
                    }))
                  }
                >
                  <option value="fixed_shares">固定張數</option>
                  <option value="cash_percent">資金百分比</option>
                </select>
              </label>

              {form.position_sizing_mode === 'fixed_shares' ? (
                <label>
                  每次買進股數
                  <input
                    type="number"
                    min={1000}
                    step={1000}
                    value={form.lot_size}
                    onWheel={(event) => event.currentTarget.blur()}
                    onChange={(event) => setForm((current) => ({ ...current, lot_size: Number(event.target.value) }))}
                  />
                </label>
              ) : (
                <label>
                  每次投入資金比例
                  <input
                    type="number"
                    min={1}
                    max={100}
                    step="0.5"
                    value={form.cash_allocation_pct}
                    onWheel={(event) => event.currentTarget.blur()}
                    onChange={(event) =>
                      setForm((current) => ({ ...current, cash_allocation_pct: Number(event.target.value) }))
                    }
                  />
                </label>
              )}

              <label>
                最多持倉數量
                <input
                  type="number"
                  min={1}
                  step={1}
                  value={form.max_open_positions}
                  onWheel={(event) => event.currentTarget.blur()}
                  onChange={(event) => setForm((current) => ({ ...current, max_open_positions: Number(event.target.value) }))}
                />
              </label>
            </div>

            <div className="info-card">
              <strong>{selectedStrategyMeta?.title ?? '策略說明'}</strong>
              <p>{describeStrategy(selectedStrategyName)}</p>
              <p>{selectedStrategyMeta?.execution_timing === 'next_market_open' ? '訊號在收盤判斷，隔日開盤成交。' : '訊號在當日收盤判斷並成交。'}</p>
              <p>
                {form.code.trim()
                  ? '本次回測會使用你手動輸入的股票清單。'
                  : defaultPoolPreview
                    ? `本次若留空，會使用系統預設清單：${defaultPoolPreview}${defaultPoolCodes.length > 8 ? ' ...' : ''}`
                    : '本次若留空，會使用系統預設清單。'}
              </p>
              <p>最多同時持有 {form.max_open_positions} 檔標的。</p>
            </div>

            <div className="inline-actions">
              <label>
                <input type="checkbox" checked={form.portfolio_mode ?? false} disabled={!!candidateSource}
                  onChange={(event) => setForm((current) => ({ ...current, portfolio_mode: event.target.checked }))} />
                以投組模式回測
              </label>
              <button className="secondary-button" type="button"
                onClick={() => preflightMutation.mutate(preflightPayload)}
                disabled={preflightMutation.isPending || runBacktestMutation.isPending}>
                {preflightMutation.isPending ? '檢查資料中…' : '檢查回測資料'}
              </button>
              <button
                className="primary-button"
                type="button"
                onClick={() => runBacktestMutation.mutate({ ...form, strategy_name: selectedStrategyName })}
                disabled={runBacktestMutation.isPending || preflightMutation.isPending || !preflightReport?.can_run}
              >
                {runBacktestMutation.isPending ? '提交中…' : '開始回測'}
              </button>
              {runBacktestMutation.data ? <button className="secondary-button" type="button"
                disabled={runBacktestMutation.isPending || preflightMutation.isPending || !preflightReport?.can_run}
                onClick={() => {
                  startNewBacktestSubmission(activeUserId, backtestSubmissionIntent(preflightPayload))
                  runBacktestMutation.mutate({ ...form, strategy_name: selectedStrategyName })
                }}>另建相同條件回測</button> : null}
            </div>

            {defaultTargetsQuery.error ? <p className="error-text">{defaultTargetsQuery.error.message}</p> : null}
            {preflightMatchesForm && preflightError ? <p role="alert">{preflightError}</p> : null}
            {preflightMutation.data && !preflightMatchesForm ? <p>條件已變更，請重新檢查回測資料。</p> : null}
            {preflightReport ? <BacktestDataPreflight report={preflightReport} /> : <p>先檢查暖機、有效區間與缺漏，再開始回測。</p>}
            {runBacktestMutation.error ? <p className="error-text">{runBacktestMutation.error.message}</p> : null}
            {runBacktestMutation.data ? <p className="success-text">任務已提交，可由任務清單追蹤。</p> : null}
          </div>
        </Panel>

        <Panel title="回測摘要" subtitle="Backtest Snapshot">
          {selectedJobId ? <QueryStatus query={selectedJobQuery} label="回測任務詳情" /> : null}
          {selectedJobQuery.data ? <BacktestJobDetails job={selectedJobQuery.data}
            retry={() => retryJobMutation.mutate(selectedJobQuery.data.id)}
            retryNew={() => {
              startNewBacktestSubmission(activeUserId, 'retry:' + selectedJobQuery.data.id)
              retryJobMutation.mutate(selectedJobQuery.data.id)
            }}
            pending={retryJobMutation.isPending} error={retryJobError} /> : null}
          {selectedBacktestId !== null ? <QueryStatus query={selectedResultQuery} label="回測詳情" /> : null}
          {resultId && selectedBacktestId === null ? <p role="alert">回測識別格式不正確。</p> : null}
          {highlightedResult ? (
            <div className="stack-form">
              <div className="info-card">
                <strong>
                  {highlightedResult.strategy_name} / {targetSummary}
                </strong>
                <p>
                  要求區間：{highlightedResult.start_date} ~ {highlightedResult.end_date}
                </p>
                {highlightedResult.is_portfolio ? <p>股票池：{highlightedResult.portfolio_codes.join(', ')}</p> : null}
                <p>最多持倉：{highlightedResult.result.max_open_positions ?? '未記錄'}</p>
              </div>
              <ExecutionPolicyDetails result={highlightedResult} />
              <BacktestExperimentDetails result={highlightedResult} pending={rerunMutation.isPending} error={rerunError}
                rerun={() => rerunMutation.mutate(highlightedResult.id)} />

              <BacktestPerformanceReport result={highlightedResult} />
              <BacktestBenchmark result={highlightedResult} />


            </div>
          ) : (
            selectedBacktestId === null ? <div className="empty-card">執行回測或開啟歷史紀錄，即可查看摘要。</div> : null
          )}
        </Panel>
      </div>

      <BacktestJobs ownerId={activeUserId} />

      {highlightedResult && !highlightedResult.is_portfolio && highlightedResult.result.timeline_version === 2 ? (
        <Panel title="回測權益曲線" subtitle="Backtest Equity">
          <p className="muted-text">起始本金 → 每日開盤執行前一日訊號 → 收盤估值。成交只影響成交日以後的資產。</p>
          <BacktestEquityChart equityCurve={highlightedResult.result.equity_curve} trades={highlightedResult.result.trades} />
        </Panel>
      ) : null}

      <Panel title={highlightedResult?.is_portfolio ? '投組權益曲線' : '回測價格圖'} subtitle="Backtest Chart">
        {highlightedResult ? (
          <div className="stack-form">
            {highlightedResult.is_portfolio ? (
              <BacktestEquityChart equityCurve={highlightedResult.result.equity_curve} trades={highlightedResult.result.trades} />
            ) : (
              <>
                {!highlightedResult.experiment ? <p className="muted-text">舊回測未保存行情快照，無法還原當時價格圖。</p> : null}
                {highlightedResult.experiment && highlightedHistoryQuery.isPending ? <p className="muted-text">正在載入回測圖表資料...</p> : null}
                {highlightedHistoryQuery.isSuccess ? (
                  <BacktestPriceChart
                    prices={highlightedHistoryQuery.data.prices}
                    trades={highlightedResult.result.trades}
                    executionTimingLabel={executionTimingLabel(highlightedResult)}
                  />
                ) : null}
                {highlightedHistoryQuery.error ? <p className="error-text">{highlightedHistoryQuery.error.message}</p> : null}
              </>
            )}
          </div>
        ) : (
          <div className="empty-card">先執行一次回測，這裡才會顯示圖表。</div>
        )}
      </Panel>

      <Panel title="交易明細" subtitle="Trade Ledger">
        {highlightedResult ? (
          highlightedResult.result.trades.length > 0 ? (
            <div className="stack-form">
              <p className="muted-text">共 {highlightedResult.result.trades.length} 筆回測交易，以下依時間由新到舊排列。</p>
              <div className="table-wrap table-wrap--scroll-y">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>訊號日</th>
                      <th>成交日</th>
                      {highlightedResult.is_portfolio ? <th>股票</th> : null}
                      <th>方向</th>
                      <th>價格</th>
                      <th>數量</th>
                      <th>原因</th>
                      <th>損益</th>
                      <th>報酬率</th>
                    </tr>
                  </thead>
                  <tbody>
                    {trades.map((trade, index) => (
                      <tr key={`${trade.date}-${trade.side}-${trade.stock_code ?? 'single'}-${index}`}>
                        <td>{trade.signal_date ?? '未記錄'}</td>
                        <td>{trade.date}</td>
                        {highlightedResult.is_portfolio ? (
                          <td>
                            {trade.stock_code} {trade.stock_name ?? ''}
                          </td>
                        ) : null}
                        <td>{trade.side}</td>
                        <td>{trade.price.toLocaleString('zh-TW', { maximumFractionDigits: 2 })}</td>
                        <td>{trade.quantity}</td>
                        <td>{trade.reason ?? '--'}</td>
                        <td className={trade.pnl !== undefined ? (trade.pnl >= 0 ? 'positive' : 'negative') : undefined}>
                          {trade.pnl !== undefined ? formatCurrency(trade.pnl) : '--'}
                        </td>
                        <td className={trade.return !== undefined ? (trade.return >= 0 ? 'positive' : 'negative') : undefined}>
                          {trade.return !== undefined ? formatPercent(trade.return) : '--'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ) : (
            <div className="empty-card">這段回測區間內沒有產生實際交易。</div>
          )
        ) : (
          <div className="empty-card">先執行一次回測，這裡才會列出交易明細。</div>
        )}
        {highlightedResult ? (
          <div className="stack-form">
            <h3>未成交訊號</h3>
            {skippedOrders === undefined ? (
              <p className="muted-text">此舊版回測未記錄未成交原因，重新執行後可查看。</p>
            ) : skippedOrders.length === 0 ? (
              <p className="muted-text">沒有因資金、行情或下單條件不足而跳過的訊號。</p>
            ) : (
              <>
                <p className="muted-text">以下 {skippedOrders.length} 筆訊號未成交，也未扣除手續費。</p>
                <div className="table-wrap table-wrap--scroll-y">
                  <table className="data-table">
                    <thead>
                      <tr><th>預計成交日</th><th>股票</th><th>方向</th><th>價格</th><th>可用資金</th><th>未成交原因</th></tr>
                    </thead>
                    <tbody>
                      {[...skippedOrders].reverse().map((order, index) => (
                        <tr key={`${order.date}-${order.stock_code}-${index}`}>
                          <td>{order.date}</td>
                          <td>{order.stock_code} {order.stock_name}</td>
                          <td>{order.side}</td>
                          <td>{order.price === null ? '無有效價格' : formatCurrency(order.price)}</td>
                          <td>{formatCurrency(order.available_cash)}</td>
                          <td>{order.reason}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        ) : null}
      </Panel>

      <Panel title="回測紀錄" subtitle="Backtest Logs">
        <QueryStatus query={backtestsQuery} label="回測紀錄" />
        <div className="inline-actions">
          <p>已選 {comparisonIds.length} 筆，選取 2 至 4 筆比較；跨頁保留選取順序。</p>
          <button type="button" disabled={comparisonIds.length < 2} onClick={() => navigate(`/backtests/compare?ids=${comparisonIds.join(',')}`)}>比較已選回測</button>
          <button type="button" disabled={comparisonIds.length === 0} onClick={() => setComparisonIds([])}>清除比較選取</button>
        </div>
        <div className="inline-actions">
          <button type="button" className="ghost-button" disabled={!beforeId || backtestsQuery.isFetching} onClick={() => changeHistoryPage()}>最新紀錄</button>
          <button type="button" className="ghost-button" disabled={(backtestsQuery.data?.length ?? 0) <= pageSize || backtestsQuery.isFetching}
            onClick={() => changeHistoryPage(pageResults[pageResults.length - 1].id)}>較早紀錄</button>
        </div>
        <div className="signal-list signal-list--scrollable">
          {pageResults.map((item) => (
            <div key={item.id}>
            <label><input type="checkbox" aria-label={`加入比較：回測 #${item.id}`} checked={comparisonIds.includes(item.id)}
              disabled={!comparisonIds.includes(item.id) && comparisonIds.length >= 4}
              onChange={(event) => setComparisonIds((current) => event.target.checked ? [...current, item.id] : current.filter((id) => id !== item.id))} />加入比較</label>
            <button
              className={clsx('signal-item signal-item-button', item.id === highlightedResult?.id && 'signal-item-button--active')}
              key={item.id}
              type="button"
              onClick={() => navigate(`/backtests/${item.id}${beforeId ? `?before_id=${beforeId}` : ''}`)}
            >
              <div>
                <p>回測 #{item.id}</p>
                <strong>
                  {item.strategy_name} / {summarizeTarget(item)}
                </strong>
                <p>
                  {item.start_date} ~ {item.end_date}
                </p>
              </div>
              <span className={`signal-badge ${item.total_return >= 0 ? 'signal-badge--buy' : 'signal-badge--sell'}`}>
                {formatPercent(item.total_return)}
              </span>
            </button>
            </div>
          ))}
          {backtestsQuery.data?.length === 0 ? <div className="empty-card">{beforeId ? '沒有更早的回測紀錄。' : '目前還沒有回測紀錄。'}</div> : null}
        </div>
      </Panel>
    </div>
  )
}
