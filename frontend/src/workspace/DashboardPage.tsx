import { useCallback, useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CandlestickChart, RefreshCw, Wallet } from 'lucide-react'
import { researchStrategy } from '../features/strategies/researchStrategy'
import { Link, useSearchParams } from 'react-router-dom'

import { api } from '../api'
import { TechnicalReviewPanel } from '../features/market/TechnicalReviewPanel'
import { getTechnicals } from '../features/market/technicals'
import { Panel } from '../shared/ui/Panel'
import { AutomationConfigEditor } from '../features/trading/AutomationConfigEditor'
import { PositionTable } from '../features/trading/PositionTable'
import { AutomationJobHistory } from '../features/trading/AutomationJobHistory'
import { QuoteQuality } from '../features/market/QuoteQuality'
import { QueryStatus } from '../shared/ui/QueryStatus'
import { StatCard } from '../shared/ui/StatCard'
import { StockAutocompleteInput } from '../shared/ui/StockAutocompleteInput'
import { formatCurrency } from '../shared/format'
import { getActiveUserId } from '../shared/storage'

function describeQuoteSource(source?: 'realtime' | 'cache' | 'unavailable') {
  switch (source) {
    case 'cache':
      return '目前顯示的是快取報價。'
    case 'unavailable':
      return '暫時拿不到即時報價。'
    default:
      return '目前顯示的是即時報價。'
  }
}

export function DashboardPage({ section = 'all', onSymbolSelected }: {
  section?: 'all' | 'market' | 'portfolio'; onSymbolSelected?: (code: string) => void
}) {
  const [searchParams, setSearchParams] = useSearchParams()
  const linkedSymbol = searchParams.get('symbol')?.trim().toUpperCase() || null
  const queryClient = useQueryClient()
  const activeUserId = getActiveUserId()
  const [symbolInput, setSymbolInput] = useState(linkedSymbol ?? '2330')
  const [resolvedStockCode, setResolvedStockCode] = useState<string | null>(null)
  const [activeSymbol, setActiveSymbol] = useState<string | null>(linkedSymbol)
  const [quoteThrottleMessage, setQuoteThrottleMessage] = useState<string | null>(null)
  const [chartStart, setChartStart] = useState('')
  const [chartEnd, setChartEnd] = useState('')
  const chartStrategy = researchStrategy(searchParams, section === 'market')
  const [autoRefreshQuote, setAutoRefreshQuote] = useState(true)
  const normalizedSymbol = (resolvedStockCode ?? symbolInput).trim().toUpperCase()
  const isSymbolReady = normalizedSymbol.length >= 4
  const activeSymbolRef = useRef<string | null>(null)
  const quoteRequestTimesRef = useRef<number[]>([])
  const queuedSymbolRef = useRef<string | null>(null)
  const queuedTimerRef = useRef<number | null>(null)

  useEffect(() => {
    activeSymbolRef.current = activeSymbol
  }, [activeSymbol])

  const updateSymbolInput = (value: string) => {
    const normalizedValue = value.trim().toUpperCase()
    setSymbolInput(value)

    if (activeSymbol && normalizedValue !== activeSymbol) {
      setActiveSymbol(null)
    }

    if (!resolvedStockCode || normalizedValue === resolvedStockCode) {
      return
    }

    setResolvedStockCode(null)
  }

  const resolveSymbol = (code: string) => {
    const normalizedCode = code.trim().toUpperCase()
    if (!normalizedCode) {
      return
    }

    setResolvedStockCode(normalizedCode)
    setSymbolInput(normalizedCode)
    requestQuoteActivation(normalizedCode)
    onSymbolSelected?.(normalizedCode)
  }

  const refreshMarketView = () => {
    if (!isSymbolReady) {
      return
    }

    setResolvedStockCode(normalizedSymbol)
    setSymbolInput(normalizedSymbol)
    requestQuoteActivation(normalizedSymbol, true)
  }

  useEffect(() => {
    return () => {
      if (queuedTimerRef.current !== null) {
        window.clearTimeout(queuedTimerRef.current)
      }
    }
  }, [])

  const userQuery = useQuery({
    queryKey: ['user', activeUserId],
    queryFn: () => api.getUser(activeUserId!),
    enabled: activeUserId !== null && section !== 'market',
  })

  const summaryQuery = useQuery({
    queryKey: ['portfolio-summary', activeUserId],
    queryFn: () => api.getPortfolioSummary(activeUserId!),
    enabled: activeUserId !== null && section !== 'market',
    staleTime: 60_000,
    retry: false,
  })

  const positionsQuery = useQuery({
    queryKey: ['positions', activeUserId],
    queryFn: () => api.getPositions(activeUserId!),
    enabled: activeUserId !== null && section !== 'market',
    staleTime: 60_000,
    retry: false,
  })

  const watchlistQuery = useQuery({
    queryKey: ['watchlist', activeUserId],
    queryFn: () => api.getWatchlist(activeUserId!),
    enabled: activeUserId !== null && section !== 'portfolio',
  })

  const strategyCatalogQuery = useQuery({
    queryKey: ['strategy-catalog'],
    queryFn: api.listStrategies,
  })

  const automationConfigQuery = useQuery({
    queryKey: ['automation-config', activeUserId],
    queryFn: () => api.getAutomationConfig(activeUserId!),
    enabled: activeUserId !== null && section !== 'market',
  })

  const runAutomationNowMutation = useMutation({
    mutationFn: api.runAutomationNow,
    onSuccess: async (result) => {
      setSearchParams((current) => { const next = new URLSearchParams(current); next.set('automation_run', result.run_id); return next })
      await queryClient.invalidateQueries({ queryKey: ['automation-jobs', activeUserId] })
      await queryClient.invalidateQueries({ queryKey: ['portfolio-summary', activeUserId] })
      await queryClient.invalidateQueries({ queryKey: ['positions', activeUserId] })
    },
  })

  const quoteQuery = useQuery({
    queryKey: ['quote', activeSymbol],
    queryFn: () => api.getQuote(activeSymbol!, { forceRefresh: true }),
    enabled: activeSymbol !== null && section !== 'portfolio',
    refetchInterval: autoRefreshQuote && activeSymbol ? 15_000 : false,
    staleTime: 0,
    refetchOnWindowFocus: false,
    retry: false,
  })

  const historyQuery = useQuery({
    queryKey: ['technical-review', activeUserId, activeSymbol, chartStrategy, chartStart, chartEnd],
    queryFn: () => getTechnicals(activeSymbol!, chartStrategy, chartStart, chartEnd),
    enabled: activeSymbol !== null && activeUserId !== null && section !== 'portfolio',
    staleTime: 30_000,
    refetchInterval: chartEnd ? false : 60_000,
    retry: false,
  })

  const refetchQuote = quoteQuery.refetch
  const refetchHistory = historyQuery.refetch
  const requestQuoteActivation = useCallback(function activate(symbol: string, forceRefetch = false) {
    const now = Date.now()
    const recentRequests = quoteRequestTimesRef.current.filter((timestamp) => now - timestamp < 5_000)
    quoteRequestTimesRef.current = recentRequests

    if (recentRequests.length < 3) {
      quoteRequestTimesRef.current = [...recentRequests, now]
      setQuoteThrottleMessage(null)
      queuedSymbolRef.current = null
      if (queuedTimerRef.current !== null) {
        window.clearTimeout(queuedTimerRef.current)
        queuedTimerRef.current = null
      }

      if (activeSymbolRef.current !== symbol) {
        setActiveSymbol(symbol)
        return
      }

      if (forceRefetch) {
        void refetchQuote()
        void refetchHistory()
      }
      return
    }

    const earliestRequest = recentRequests[0]
    const waitMs = Math.max(0, 5_000 - (now - earliestRequest)) + 50
    queuedSymbolRef.current = symbol
    setQuoteThrottleMessage(`查詢過於頻繁，約 ${Math.ceil(waitMs / 1000)} 秒後會自動重試。`)

    if (queuedTimerRef.current !== null) {
      window.clearTimeout(queuedTimerRef.current)
    }

    queuedTimerRef.current = window.setTimeout(() => {
      queuedTimerRef.current = null
      const queuedSymbol = queuedSymbolRef.current
      queuedSymbolRef.current = null
      if (!queuedSymbol) {
        return
      }
      activate(queuedSymbol, true)
    }, waitMs)
  }, [refetchQuote, refetchHistory])

  if (activeUserId === null) {
    return (
      <div className="empty-workspace">
        <h2>還沒有啟用工作區</h2>
        <p>先建立工作區，才能開始管理持股、同步資料與執行策略。</p>
        <Link to="/setup" className="primary-button">
          前往工作區設定
        </Link>
      </div>
    )
  }

  const manualExecutionFailed = Boolean(runAutomationNowMutation.data?.status === 'failed' || runAutomationNowMutation.data?.status === 'partial' || runAutomationNowMutation.data?.failed_users.length
    || runAutomationNowMutation.data?.execution_details.some((detail) => detail.execution?.status === 'FAILED'))
  const manualExecutionSummary = runAutomationNowMutation.data
    ? runAutomationNowMutation.data.reason === 'no_enabled_plan'
      ? null
      : runAutomationNowMutation.data.skipped
      ? `這次手動執行已略過：${runAutomationNowMutation.data.reason ?? '無可執行項目'}。`
      : runAutomationNowMutation.data.processed_users === 0 && !manualExecutionFailed
        ? '這次沒有執行策略計畫，請確認計畫已啟用。'
        : manualExecutionFailed
          ? '策略計畫檢查含失敗項目，請查看執行明細。'
          : `你的策略計畫已檢查完成，共 ${runAutomationNowMutation.data.execution_details.length} 筆執行明細。`
    : null

  const positionsPanel = <Panel title="目前持倉" subtitle="Portfolio">
    <QueryStatus expires query={positionsQuery} label="持倉" />
    {positionsQuery.data !== undefined ? <PositionTable positions={positionsQuery.data} portfolio={section === 'portfolio'} /> : null}
  </Panel>

  return (
    <div className="page-grid">
      {section === 'all' ? <section className="hero-strip">
        <div>
          <p className="hero-kicker">Workspace</p>
          <h2>{userQuery.data ? `${userQuery.data.username} 的工作臺` : '載入工作區中...'}</h2>
          <p>把即時報價、工作區部位與自動化策略設定集中在同一個視角裡，方便你快速檢查今天的市場與策略節奏。</p>
        </div>
      </section> : null}

      {section !== 'market' ? <>
      <QueryStatus expires query={summaryQuery} label="資產資料" />
      <div className="stats-grid">
        <StatCard label="可用現金" value={summaryQuery.data ? formatCurrency(summaryQuery.data.available_cash) : summaryQuery.isPending ? '讀取中…' : '未知'} icon={<Wallet size={18} />} />
        <StatCard label="持股市值" value={summaryQuery.data ? formatCurrency(summaryQuery.data.market_value) : summaryQuery.isPending ? '讀取中…' : '未知'} icon={<CandlestickChart size={18} />} />
        <StatCard label="總權益" value={summaryQuery.data ? formatCurrency(summaryQuery.data.total_equity) : summaryQuery.isPending ? '讀取中…' : '未知'} />
        <StatCard
          label="未實現損益"
          value={summaryQuery.data ? formatCurrency(summaryQuery.data.unrealized_pnl) : summaryQuery.isPending ? '讀取中…' : '未知'}
          accent={summaryQuery.data ? summaryQuery.data.unrealized_pnl >= 0 ? 'positive' : 'negative' : 'default'}
        />
      </div>
      </> : null}
      {section === 'portfolio' ? positionsPanel : null}

      <div className="dashboard-focus-grid">
        {section !== 'portfolio' ?
        <Panel title="市場觀察" subtitle="Market View">
          <div className="stack-form">
            <div className="form-grid form-grid--three">
              <label>
                股票代碼
                <StockAutocompleteInput
                  value={symbolInput}
                  onChange={updateSymbolInput}
                  onResolved={(stock) => resolveSymbol(stock.code)}
                  placeholder="例如 2330 或輸入股票名稱"
                />
              </label>
              <label>
                開始日期
                <input type="date" value={chartStart} onChange={(event) => setChartStart(event.target.value)} />
              </label>
              <label>
                結束日期
                <input type="date" value={chartEnd} onChange={(event) => setChartEnd(event.target.value)} />
              </label>
            </div>

            <div className="inline-actions">
              {chartStart || chartEnd ? <button type="button" className="ghost-button"
                onClick={() => { setChartStart(''); setChartEnd('') }}>回到最新日線</button> : null}
              <button className="ghost-button" type="button" onClick={refreshMarketView}>
                <RefreshCw size={16} />
                重新整理報價
              </button>
              <button
                className={autoRefreshQuote ? 'primary-button' : 'ghost-button'}
                type="button"
                onClick={() => setAutoRefreshQuote((current) => !current)}
              >
                {autoRefreshQuote ? '已啟用自動刷新' : '啟用自動刷新'}
              </button>
            </div>

            {watchlistQuery.data && watchlistQuery.data.length > 0 ? (
              <div className="chip-row">
                {watchlistQuery.data.slice(0, 8).map((item) => (
                  <button key={item.id} className="chip-button" type="button" onClick={() => resolveSymbol(item.code)}>
                    {item.code}
                  </button>
                ))}
              </div>
            ) : null}

            {activeSymbol ? <TechnicalReviewPanel key={`${activeSymbol}:${chartStrategy}:${chartStart}:${chartEnd}`}
              code={activeSymbol} review={historyQuery.data} error={historyQuery.error?.message}
              strategy={chartStrategy} strategies={strategyCatalogQuery.data ?? []} />
              : <p className="muted-text">選擇股票或按「重新整理報價」查看日線。日期留白時顯示最近 252 個交易日。</p>}
            {strategyCatalogQuery.error && <p role="alert">{strategyCatalogQuery.error.message}</p>}
            {quoteQuery.data ? (
              <div className="quote-card quote-card--inline">
                <div>
                  <span>{quoteQuery.data.name ?? quoteQuery.data.code}</span>
                  <strong>
                    {quoteQuery.data.latest_trade_price
                      ? formatCurrency(quoteQuery.data.latest_trade_price)
                      : '--'}
                  </strong>
                </div>
                <div className="quote-meta">
                  <QuoteQuality key={`${activeSymbol}-${quoteQuery.dataUpdatedAt}`} quote={quoteQuery.data} receivedAt={quoteQuery.dataUpdatedAt} />
                  <p>{describeQuoteSource(quoteQuery.data.latest_trade_price_source)}</p>
                  <p>開盤 {quoteQuery.data.open_price ?? '--'}</p>
                  <p>最高 {quoteQuery.data.high_price ?? '--'}</p>
                  <p>最低 {quoteQuery.data.low_price ?? '--'}</p>
                  <p>成交量 {quoteQuery.data.accumulate_trade_volume ?? '--'}</p>
                </div>
              </div>
            ) : null}

            {quoteThrottleMessage ? <p className="muted-text">{quoteThrottleMessage}</p> : null}
            {quoteQuery.data?.warning_message ? <p className="muted-text">{quoteQuery.data.warning_message}</p> : null}
            {quoteQuery.error ? <p className="error-text">{quoteQuery.error.message}</p> : null}
          </div>
        </Panel> : null}

        {section !== 'market' ?
        <Panel title={section === 'portfolio' ? '模擬策略計畫' : '工作臺執行策略'} subtitle="Auto Execution">
          <p className="muted-text">改策略會影響新進場。可確認來源的模擬部位沿用原進場策略，版本不相容時暫停自動退出。匯入或混合部位若無進場紀錄，依目前計畫評估。</p>
          {section === 'portfolio' && automationConfigQuery.data ? <>
            <p>{strategyCatalogQuery.data?.find((strategy) => strategy.name === automationConfigQuery.data.strategy_name)?.title ?? automationConfigQuery.data.strategy_name} · {automationConfigQuery.data.enabled ? '已啟用' : '已暫停'} · 最多持有 {automationConfigQuery.data.max_open_positions} 檔</p>
            {!automationConfigQuery.data.policy_compatible ? <p role="alert">計畫政策已更新，請展開設定檢視並重新儲存後執行。</p> : null}
          </> : null}
          <details open={section === 'all'}><summary>策略與執行設定</summary>
          {automationConfigQuery.data ? <AutomationConfigEditor
            key={activeUserId}
            config={automationConfigQuery.data}
            strategies={strategyCatalogQuery.data ?? []}
            onSaved={(updated) => queryClient.setQueryData(['automation-config', activeUserId], updated)}
          /> : null}
          </details>
          <div className="strategy-focus-card">
            <div className="inline-actions">
              <button
                className="primary-button"
                type="button"
                onClick={() => runAutomationNowMutation.mutate()}
                disabled={!automationConfigQuery.data || runAutomationNowMutation.isPending}
              >
                {runAutomationNowMutation.isPending ? '手動執行中...' : '手動執行計畫'}
              </button>
              {automationConfigQuery.data && <Link
                to={`/research?view=backtest&candidate_strategy=${encodeURIComponent(automationConfigQuery.data.strategy_name)}`}
                className="ghost-button">檢視此策略回測</Link>}
            </div>
            <p className="muted-text">回測僅帶入已生效的策略。請另確認股票池、資金與部位設定。回測使用次日開盤價，模擬交易使用執行時報價。</p>

            {automationConfigQuery.error ? <p className="error-text">{automationConfigQuery.error.message}</p> : null}
            {runAutomationNowMutation.error ? <p className="error-text">{runAutomationNowMutation.error.message}</p> : null}
            {manualExecutionSummary ? <p className={manualExecutionFailed ? 'error-text' : 'muted-text'}>{manualExecutionSummary}</p> : null}
          </div>
        </Panel> : null}
      </div>

      {section !== 'market' ? <>
      <AutomationJobHistory ownerId={activeUserId} />

      {section === 'all' ? positionsPanel : null}
      </> : null}
    </div>
  )
}
