import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'

import { api } from '../api'
import { Panel } from '../components/Panel'
import { QueryStatus } from '../components/QueryStatus'
import { DailyDataStatus } from '../components/DailyDataStatus'
import { signalCategory as normalizeSignalTab, signalTabLabels, type SignalTab } from '../lib/signals'
import { clsx, formatCurrency } from '../lib/format'
import { getActiveUserId } from '../lib/storage'

const ALL_INDUSTRIES = '__ALL_INDUSTRIES__'
const executionLabels: Record<string, string> = {
  APPLIED: '已成交', FILLED: '已成交', REJECTED: '已拒絕', FAILED: '失敗', SKIPPED: '已略過', BLOCKED: '已阻擋', PENDING: '處理中',
}
const strategyReasons: Record<string, string> = {
  trend_above_sma200_and_rsi2_below_5: '收盤價高於 200 日均線，且 RSI(2) 低於 5。',
  rsi2_above_70: 'RSI(2) 高於 70，符合出場條件。',
  close_above_entry_price: '收盤價高於進場成本，符合出場條件。',
  max_hold_2_days: '已達兩個交易日的持有期限。',
  holding_wait_exit: '持有中，尚未符合出場條件。',
  entry_condition_not_met: '尚未符合進場條件。',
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

export function StrategySignalsPage() {
  const activeUserId = getActiveUserId()
  const [selectedSignalTab, setSelectedSignalTab] = useState<SignalTab>('SELL')
  const [selectedIndustry, setSelectedIndustry] = useState<string>(ALL_INDUSTRIES)
  const signalTabs: SignalTab[] = ['SELL', 'HOLD', 'BUY', 'BLOCKED', 'UNKNOWN']

  const signalsQuery = useQuery({
    queryKey: ['signals', 'latest'],
    queryFn: () => api.listSignals({ latestOnly: true }),
    staleTime: 30_000,
    refetchInterval: 30_000,
    retry: false,
  })

  const tradesQuery = useQuery({
    queryKey: ['portfolio-trades', activeUserId],
    queryFn: () => api.getTrades(activeUserId!, 30),
    enabled: activeUserId !== null,
    staleTime: 30_000,
    retry: false,
  })
  const ordersQuery = useQuery({
    queryKey: ['portfolio-orders', activeUserId],
    queryFn: () => api.getOrders(activeUserId!),
    enabled: activeUserId !== null,
    staleTime: 30_000,
    refetchInterval: 30_000,
    retry: false,
  })

  const latestSignals = signalsQuery.data ?? []
  const industryOptions = Array.from(new Set(latestSignals.map((signal) => getIndustryLabel(signal.industry)))).sort(
    (left, right) => left.localeCompare(right, 'zh-Hant'),
  )
  const industryScopedSignals = latestSignals.filter((signal) => {
    if (selectedIndustry === ALL_INDUSTRIES) {
      return true
    }
    return getIndustryLabel(signal.industry) === selectedIndustry
  })
  const filteredSignals = industryScopedSignals.filter(
    (signal) => normalizeSignalTab(signal) === selectedSignalTab,
  )

  return (
    <div className="page-grid">
      <section className="hero-strip">
        <div>
          <p className="hero-kicker">策略觀察</p>
          <h2>最新策略訊號</h2>
          <p>
            顯示每檔股票與策略的最新分析紀錄，可依產業與訊號篩選。
          </p>
        </div>
      </section>

      <div className="metric-grid">
        <article className="metric-card">
          <span>最新紀錄</span>
          <strong>{signalsQuery.data ? industryScopedSignals.length : '—'}</strong>
        </article>
        <article className="metric-card">
          <span>賣出訊號</span>
          <strong>{signalsQuery.data ? industryScopedSignals.filter((signal) => normalizeSignalTab(signal) === 'SELL').length : '—'}</strong>
        </article>
        <article className="metric-card">
          <span>持有訊號</span>
          <strong>{signalsQuery.data ? industryScopedSignals.filter((signal) => normalizeSignalTab(signal) === 'HOLD').length : '—'}</strong>
        </article>
        <article className="metric-card">
          <span>買入訊號</span>
          <strong>{signalsQuery.data ? industryScopedSignals.filter((signal) => normalizeSignalTab(signal) === 'BUY').length : '—'}</strong>
        </article>
      </div>

      <div className="dashboard-columns dashboard-columns--wide">
        <Panel
          title="策略訊號"
          subtitle="最新分析"
          action={
            <div className="signal-toolbar">
              <label className="signal-filter-field">
                <span>產業</span>
                <select value={selectedIndustry} onChange={(event) => setSelectedIndustry(event.target.value)}>
                  <option value={ALL_INDUSTRIES}>全部產業</option>
                  {industryOptions.map((industry) => (
                    <option key={industry} value={industry}>
                      {industry}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          }
        >
          <div className="stack-form">
            <QueryStatus query={signalsQuery} label="策略訊號" />
            <div className="tab-row" role="tablist" aria-label="訊號類型">
              {signalTabs.map((tab) => {
                const count = industryScopedSignals.filter((signal) => normalizeSignalTab(signal) === tab).length
                return (
                  <button
                    key={tab}
                    className={clsx('tab-button', selectedSignalTab === tab && 'tab-button--active')}
                    type="button"
                    role="tab"
                    aria-selected={selectedSignalTab === tab}
                    onClick={() => setSelectedSignalTab(tab)}
                  >
                    {signalTabLabels[tab]} {signalsQuery.data ? count : '—'}
                  </button>
                )
              })}
            </div>

            <div className="signal-list signal-list--scrollable">
              {filteredSignals.map((signal) => (
                <article className="signal-item signal-item--stacked" key={signal.id}>
                  <div className="signal-item-copy">
                    <div className="signal-item-head">
                      <strong>
                        {signal.strategy_name} / {signal.stock_code} {signal.stock_name}
                      </strong>
                      <span className="signal-industry-tag">{getIndustryLabel(signal.industry)}</span>
                    </div>
                    <p>策略理由：{strategyReasons[signal.signal_reason ?? ''] ?? signal.signal_reason ?? '未記錄'}</p>
                    {normalizeSignalTab(signal) === 'UNKNOWN' ? <p className="error-text">未知訊號（{signal.signal}），不可作為交易建議。</p> : null}
                    {signal.execution ? <p>執行結果：{executionLabels[signal.execution.status] ?? signal.execution.status}，{signal.execution.message}</p> : null}
                    <DailyDataStatus state={signal.data_readiness} />
                    <div className="signal-meta">
                      <span>分析時間 {formatDateTime(signal.created_at)}</span>
                      <span>訊號日期 {formatDateTime(signal.signal_time)}</span>
                    </div>
                  </div>
                  <span className={signalBadge(normalizeSignalTab(signal))}>{signalTabLabels[normalizeSignalTab(signal)]}</span>
                </article>
              ))}
              {signalsQuery.data?.length === 0 ? <div className="empty-card">目前還沒有策略訊號。</div> : null}
              {latestSignals.length > 0 && filteredSignals.length === 0 ? (
                <div className="empty-card">目前篩選條件下沒有 {signalTabLabels[selectedSignalTab]} 訊號。</div>
              ) : null}
            </div>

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
