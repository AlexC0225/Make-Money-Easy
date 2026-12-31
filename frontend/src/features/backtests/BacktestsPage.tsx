import { useSession } from '../../shared/session/session'
import { useCapital } from './capital'
import { OpportunityContext } from '../strategies/OpportunityContext'
import { CapitalInput } from './CapitalInput'
import { coverageRules } from '../market/coverage'
import { StockAutocompleteInput } from '../../shared/ui/StockAutocompleteInput'
import { ResultBrief } from './ResultBrief'
import { BacktestPerformanceReport } from './BacktestPerformanceReport'
import { BacktestBenchmark } from './BacktestBenchmark'
import { useEffect, useRef, useState } from 'react'
import './BacktestLayout.css'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { researchStrategy } from '../strategies/researchStrategy'

import { api } from '../../api'
import { isApiError, request } from '../../api/client'
import { BacktestExperimentDetails } from './BacktestExperimentDetails'
import { CandidateBacktestSource } from './CandidateBacktestSource'
import { BacktestDataPreflight } from './BacktestDataPreflight'
import { BacktestJobDetails, BacktestJobs } from './BacktestJobs'
import { BacktestEquityChart } from './BacktestEquityChart'
import { BacktestMarketChart } from './BacktestMarketChart'
import { BacktestPriceChart } from './BacktestPriceChart'
import { ExecutionPolicyDetails } from './ExecutionPolicyDetails'
import { executionTimingLabel } from './backtest'
import { lookbackStartDate, taipeiDateInput } from './backtestPlanning'
import { backtestSubmissionIntent, startNewBacktestSubmission, submitWithIdentity } from './backtestSubmission'
import { backtestJobUrl, withResearchContext } from './researchNavigation'
import { Panel } from '../../shared/ui/Panel'
import { QueryStatus } from '../../shared/ui/QueryStatus'
import { clsx, formatCurrency, formatPercent } from '../../shared/format'
import { getActiveUserId, getBacktestStrategy, setBacktestStrategy } from '../../shared/storage'
import type { BacktestResult, BacktestRunPayload, BacktestTrade, CandidateBacktestContext } from '../../api/contracts'

type BacktestForm = Omit<BacktestRunPayload, 'initial_cash'> & { initial_cash: string }

type HistoryFill = {
  code: string
  required_start: string
  through: string
  added: number
  remaining: number
  before_listing: number
  unavailable_months: string[]
}

function createInitialBacktestForm(source?: CandidateBacktestContext): BacktestForm {
  const today = taipeiDateInput()

  return {
    ...(source ? { source_candidate_batch_id: source.batch_id } : {}),
    code: source?.stock_code ?? '',
    strategy_name: source?.strategy?.name ?? getBacktestStrategy() ?? 'sma200_trend',
    start_date: source?.available_start ?? lookbackStartDate(today, 12)!,
    end_date: source?.available_end ?? today,
    initial_cash: '',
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
  const { pathname } = useLocation()
  const { resultId } = useParams()
  const batchId = search.get('candidate_batch')
  const code = search.get('candidate_code')
  const source = useQuery({ queryKey: ['candidate-backtest-context', batchId, code],
    queryFn: () => api.getCandidateBacktestContext(batchId!, code!), enabled: !!batchId && !!code && !resultId && !search.get('job'), retry: false })
  if (batchId !== null && !resultId && !search.get('job')) {
    if (!batchId || !code) return <div className="info-card"><p role="alert">候選來源缺少批次或股票代碼。</p><Link to="/signals">返回股票研究</Link></div>
    return <div className="page-grid">
      <QueryStatus query={source} label="候選回測條件" />
      {source.data ? source.data.unavailable_reason || !source.data.strategy
        ? <CandidateBacktestSource source={source.data} />
        : <BacktestWorkspace key={`${batchId}:${code}`} candidateSource={source.data} /> : null}
    </div>
  }
  return <BacktestWorkspace key="general" initialCode={search.get('symbol') ?? ''}
    initialStrategy={pathname === '/research' ? researchStrategy(search) : search.get('candidate_strategy')} />
}

function BacktestWorkspace({ candidateSource, initialCode = '', initialStrategy }: {
  candidateSource?: CandidateBacktestContext; initialCode?: string; initialStrategy?: string | null
}) {
  const [comparisonIds, setComparisonIds] = useState<number[]>([])
  const activeUserId = getActiveUserId()
  const queryClient = useQueryClient()
  const { localPersonalMode: local } = useSession()
  const budget = useCapital('TWD')
  const [form, setForm] = useState<BacktestForm>(() => {
    const initial = createInitialBacktestForm(candidateSource)
    if (local) {
      initial.position_sizing_mode = 'cash_percent'
      initial.cash_allocation_pct = 100
    } else {
      initial.initial_cash = '1000000'
    }
    return { ...initial, code: candidateSource?.stock_code ?? initialCode, strategy_name: initialStrategy || initial.strategy_name }
  })
  const [useSaved, setUseSaved] = useState(!!candidateSource)
  const [routeCode, setRouteCode] = useState(initialCode)
  if (routeCode !== initialCode) {
    setRouteCode(initialCode)
    if (!candidateSource && initialCode !== form.code) {
      setForm({ ...form, code: initialCode, portfolio_mode: false })
    }
  }
  const [progress, setProgress] = useState('')
  const [lookback, setLookback] = useState(candidateSource ? 'custom' : '12')
  const navigate = useNavigate()
  const { resultId } = useParams()
  const [searchParams, setSearchParams] = useSearchParams()
  const selectedJobId = searchParams.get('job')
  const selectedJobQuery = useQuery({
    queryKey: ['backtest-job', activeUserId, selectedJobId],
    queryFn: () => api.getBacktestJob(selectedJobId!), enabled: selectedJobId !== null,
    refetchInterval: query => ['running', 'queued'].includes(query.state.data?.status ?? '') ? 1000 : false,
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

  // Local rule links update the URL while the date, sizing and cash inputs stay mounted.
  const selectedStrategyName = candidateSource?.strategy?.name ?? (local && initialStrategy ? initialStrategy
    : strategyCatalogQuery.data?.some((strategy) => strategy.name === form.strategy_name)
      ? form.strategy_name
      : strategyCatalogQuery.data?.[0]?.name ?? form.strategy_name)

  const defaultTargetsQuery = useQuery({
    queryKey: ['backtest-default-targets', activeUserId, selectedStrategyName],
    queryFn: () => api.getSyncTargets(activeUserId ?? undefined, selectedStrategyName),
    staleTime: 60_000,
    retry: false,
    enabled: !local && !form.code.trim(),
  })

  const initialCash = local ? budget.amount : Number(form.initial_cash)
  const cashError = local ? budget.problem : !form.initial_cash.trim() ? '請輸入預計投入的本金。'
    : !Number.isFinite(initialCash) || initialCash <= 0 ? '預計投入本金必須是大於 0 的有效金額。' : undefined
  const datesError = !lookbackStartDate(form.start_date, 0) || !lookbackStartDate(form.end_date, 0)
    ? '請填寫有效的開始日期與結束日期。'
    : form.end_date < form.start_date ? '結束日期不可早於開始日期。' : undefined
  const allocationError = !local ? '' :
    !Number.isInteger(form.max_open_positions) || form.max_open_positions < 1 ? '最多持倉數量必須是正整數。'
      : form.position_sizing_mode === 'fixed_shares' && (form.lot_size < 1000 || form.lot_size % 1000 !== 0) ? '每次買進股數需為 1,000 的正整數倍。'
        : form.position_sizing_mode === 'cash_percent' && (form.cash_allocation_pct <= 0 || form.cash_allocation_pct > 100)
          ? '每次投入資金比例需大於 0 且不超過 100%。' : ''
  const targetCodes = local && form.portfolio_mode
    ? form.code.trim().split(/[\s,，、]+/).filter(Boolean).join(',')
    : form.code
  const validPlan = !cashError && !datesError && !allocationError && (!local || Boolean(targetCodes.trim()))
  const preflightPayload: BacktestRunPayload = { ...form, initial_cash: initialCash, strategy_name: selectedStrategyName,
    user_id: activeUserId ?? undefined, source_candidate_batch_id: useSaved ? form.source_candidate_batch_id : undefined }
  if (local) {
    preflightPayload.code = targetCodes
    // Inactive fields can still contain an incomplete draft. The API validates both sizes.
    if (form.position_sizing_mode === 'fixed_shares' && !(form.cash_allocation_pct > 0 && form.cash_allocation_pct <= 100)) {
      preflightPayload.cash_allocation_pct = 100
    }
    if (form.position_sizing_mode === 'cash_percent' && (!Number.isInteger(form.lot_size) || form.lot_size < 1)) {
      preflightPayload.lot_size = 1000
    }
  }
  if (local && !budget.custom) {
    delete preflightPayload.initial_cash
    preflightPayload.cash_scope = budget.scope
    preflightPayload.expected_cash = budget.amount
  }
  const preflightMutation = useMutation({
    onError: error => budget.refreshOnConflict(error),
    mutationFn: async ({ payload, fill }: { payload: BacktestRunPayload; fill: boolean }) => {
      const fills: HistoryFill[] = []
      if (fill) {
        const { strategy_name, start_date, end_date } = payload
        const codes = [...new Set(payload.code.split(/[,\n]/).map(value => value.trim().toUpperCase()).filter(Boolean))]
        if (!codes.length) {
          const targets = await api.getSyncTargets(activeUserId ?? undefined, strategy_name)
          codes.push(...(targets.entry_candidate_codes ?? []))
        }
        for (const [index, code] of codes.entries()) {
          setProgress(`正在準備 ${code} 的日線與暖機資料（${index + 1} / ${codes.length}）`)
          fills.push(await request<HistoryFill>('/backtests/prepare-history', {
            method: 'POST', body: JSON.stringify({ code, strategy_name, start_date, end_date }),
          }))
        }
      }
      setProgress('檢查有效區間與行情品質…')
      return { report: await api.preflightBacktest(payload), fills }
    },
  })
  const preflightMatchesForm = validPlan && JSON.stringify(preflightMutation.variables?.payload) === JSON.stringify(preflightPayload)
  const preflightReport = preflightMatchesForm ? preflightMutation.data?.report : undefined
  const preflightError = isApiError(preflightMutation.error) && typeof preflightMutation.error.detail === 'string'
    ? preflightMutation.error.detail : preflightMutation.error?.message

  const runBacktestMutation = useMutation({
    onError: error => budget.refreshOnConflict(error),
    mutationFn: (payload: BacktestRunPayload) => {
      const request = { ...payload, user_id: activeUserId ?? undefined }
      return submitWithIdentity(activeUserId, backtestSubmissionIntent(request), (key) => api.submitBacktestJob(request, key))
    },
    onMutate: () => window.location.href,
    onSuccess: async (job, payload, originUrl) => {
      // A confirmed local submission can be repeated after the next asset import.
      // Keep the key for a lost response, so retrying it cannot enqueue twice.
      if (local) startNewBacktestSubmission(activeUserId, backtestSubmissionIntent(payload))
      setBacktestStrategy(job.request.strategy_name)
      const current = new URLSearchParams(window.location.search)
      if (window.location.href === originUrl) {
        navigate(backtestJobUrl(`/backtests?job=${job.id}`, job, current))
      }
      await queryClient.invalidateQueries({ queryKey: ['backtest-jobs', activeUserId] })
    },
  })

  const retryJobMutation = useMutation({
    mutationFn: (jobId: string) => submitWithIdentity(activeUserId, 'retry:' + jobId, (key) => api.retryBacktestJob(jobId, key)),
    onSuccess: async (job, sourceId) => {
      if (selectedJobId === sourceId) navigate(backtestJobUrl(`/backtests?job=${job.id}`, job, searchParams))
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
      if (window.location.href === originUrl) navigate(withResearchContext(`/backtests/${result.id}`, searchParams))
      void queryClient.invalidateQueries({ queryKey: ['backtests', activeUserId] })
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
      ...(defaultTargetsQuery.data?.entry_candidate_codes ?? []),
    ]),
  )
  const defaultPoolPreview = defaultPoolCodes.slice(0, 8).join(', ')

  const busy = preflightMutation.isPending || runBacktestMutation.isPending
  const resultOpen = Boolean(selectedJobId || resultId)
  const showHistory = useLocation().hash === '#history'
  const hasHistory = showHistory || pageResults.length > 0 || Boolean(beforeId)
  const history = useRef<HTMLDetailsElement>(null)
  useEffect(() => {
    if (showHistory && history.current) {
      history.current.open = true
      history.current.querySelector('summary')?.focus()
      history.current.scrollIntoView({ block: 'start' })
    }
  }, [showHistory])
  async function verifyAndRun(fill: boolean) {
    if (!validPlan || busy) return
    const originUrl = window.location.href
    const payload = fill ? { ...preflightPayload, source_candidate_batch_id: undefined } : preflightPayload
    if (fill) setUseSaved(false)
    try {
      const { report } = await preflightMutation.mutateAsync({ payload, fill })
      if (report.can_run && window.location.href === originUrl) runBacktestMutation.mutate(payload)
    } catch {
      // The preflight mutation exposes its error alongside the original inputs.
    }
  }
  function chooseSymbol(code: string) {
    setForm(current => ({ ...current, code }))
    if (resultOpen || candidateSource || searchParams.get('symbol') === code) return
    const next = new URLSearchParams(searchParams)
    next.set('symbol', code)
    next.delete('origin')
    setSearchParams(next, { replace: true })
  }
  const localForm = local && <section className="lab-plan">
    <fieldset disabled={busy}>
      <div className="lab-columns">
        <div>
          <h2>{form.portfolio_mode ? '用固定清單驗證進出時機' : '用一檔股票驗證進出時機'}</h2>
          {candidateSource ? <CandidateBacktestSource source={candidateSource} /> : null}
          <div className="lab-target">
            {form.portfolio_mode
              ? <label>股票清單<input value={form.code} placeholder="代碼以逗號分隔" onChange={event =>
                setForm({ ...form, code: event.target.value })} /></label>
              : <label>台股名稱或代碼<StockAutocompleteInput value={form.code} placeholder="輸入名稱或代碼"
                  onChange={value => setForm(prev => ({ ...prev, code: value }))}
                  onResolved={stock => {
                    const value = form.code.trim()
                    if (value === stock.name || value.toUpperCase() === stock.code) chooseSymbol(stock.code)
                  }} /></label>}
              <label>回溯期間
                <select aria-label="回溯期間" value={lookback} onChange={(event) => {
                  const next = event.target.value
                  const start = next === 'custom' ? undefined : lookbackStartDate(form.end_date, Number(next))
                  setLookback(start ? next : 'custom')
                  if (start) setForm((current) => ({ ...current, start_date: start }))
                }}>
                  <option value="custom">自訂日期</option>
                  <option value="1">近 1 個月</option>
                  <option value="3">近 3 個月</option>
                  <option value="6">近 6 個月</option>
                  <option value="12">近 1 年</option>
                  <option value="36">近 3 年</option>
                  <option value="60">近 5 年</option>
                </select>
              </label>
          </div>
          <p>{form.start_date} 至 {form.end_date} · 收盤判斷，次日開盤模擬成交</p>
          <details open={lookback === 'custom' || undefined} className="lab-advanced">
            <summary>調整日期與部位</summary>
            <div className="lab-target">
              <label>
                開始日期
                <input
                  type="date"
                  value={form.start_date}
                  aria-invalid={Boolean(datesError)} aria-describedby={datesError ? 'backtest-dates-error' : undefined}
                  onChange={(event) => { setLookback('custom'); setForm((current) => ({ ...current, start_date: event.target.value })) }}
                />
              </label>

              <label>
                結束日期
                <input
                  type="date"
                  value={form.end_date}
                  aria-invalid={Boolean(datesError)} aria-describedby={datesError ? 'backtest-dates-error' : undefined}
                  onChange={(event) => {
                    const end = event.target.value
                    setForm((current) => ({ ...current, end_date: end,
                      start_date: lookback === 'custom' ? current.start_date : lookbackStartDate(end, Number(lookback)) ?? current.start_date }))
                  }}
                />
              </label>
              {datesError ? <p id="backtest-dates-error" className="lab-input-error" role="alert">{datesError}</p> : null}
              <label>
                部位計算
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
                  每次投入資金比例（%）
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
              <label>
                <input type="checkbox" checked={form.portfolio_mode ?? false} disabled={!!candidateSource}
                  onChange={(event) => setForm((current) => ({ ...current, portfolio_mode: event.target.checked }))} />
                以投組模式回測
              </label>

            </div>
          </details>
          {allocationError ? <p role="alert">{allocationError}</p>
            : <small>{form.position_sizing_mode === 'cash_percent' ? '每筆按可用現金的 ' + form.cash_allocation_pct + '% 計算可負擔股數' : '每次模擬買進 ' + form.lot_size + ' 股'}，計入費稅。實際持股不變。</small>}
        </div>
        <div className="lab-side">
          <CapitalInput budget={budget} disabled={busy} />
          <div className="close-actions">
            <button type="button" className="primary-button" disabled={!validPlan || busy}
              onClick={() => void verifyAndRun(false)}>{busy ? '處理中…' : '開始驗證'}</button>
            {(!preflightReport?.can_run && (preflightReport || preflightError)) &&
              <button type="button" disabled={!validPlan || busy} onClick={() => void verifyAndRun(true)}>補齊日線再驗證</button>}
          </div>
          <small>先自動檢查資料，若有缺口會列出原因。</small>
        </div>
      </div>
    </fieldset>
            {preflightMutation.isPending && <p role="status">{progress}</p>}
            {preflightMatchesForm && preflightMutation.data?.fills.map(fill => <div key={fill.code} className="info-card">
              <strong>{fill.code} 已補入 {fill.added} 筆日線</strong>
              <p>含暖機期間 {fill.required_start} ～ {fill.through}</p>
              {fill.before_listing > 0 && <p>上市前 {fill.before_listing} 個交易日沒有行情。</p>}
              {fill.remaining > 0 && <p role="alert">仍有 {fill.remaining} 個交易日缺少可用行情。請核對下方有效區間。{fill.unavailable_months.length > 0 && ` 來源未提供完整資料的月份有 ${fill.unavailable_months.join('、')}。`}</p>}
            </div>)}
            {defaultTargetsQuery.error ? <p className="error-text">{defaultTargetsQuery.error.message}</p> : null}
            {preflightError && (preflightMatchesForm ||
              (isApiError(preflightMutation.error) && preflightMutation.error.status === 409)) &&
              <p role="alert">{preflightError}</p>}

    {preflightReport && !preflightReport.can_run && <BacktestDataPreflight report={preflightReport} />}
    {runBacktestMutation.error && <p role="alert">{isApiError(runBacktestMutation.error)
      && typeof runBacktestMutation.error.detail === 'string' ? runBacktestMutation.error.detail : runBacktestMutation.error.message}</p>}
  </section>

  return (
    <div className={local ? 'page-grid tw-lab' : 'page-grid backtest-page'}>
      {local && <OpportunityContext symbol={form.code} />}
      {local ? (resultOpen ? <details key={selectedJobId ?? resultId} className="lab-fold">
        <summary>調整條件，建立新驗證</summary>{localForm}</details> : localForm) : <>
      <section className="hero-strip">
        <div>
          <p className="hero-kicker">Backtest Lab</p>
          <h2>回測分析</h2>
          <p>用固定股票清單回看進出場規則。要比較逐日選股和資金配置，請到 <Link to={`/research?view=validation&candidate_strategy=${encodeURIComponent(selectedStrategyName)}`}>策略驗證</Link>。</p>
        </div>
      </section>

      </>}
      <div className={local ? 'lab-summary' : 'backtest-layout'}>
        {!local && <>
        <Panel title="回測設定" subtitle="本金與回溯區間">
          <div className="stack-form">
            {candidateSource ? <CandidateBacktestSource source={candidateSource} /> : null}
            <div className="backtest-form-grid">
              <label>
                股票代碼 / 投資清單
                <textarea
                  aria-label="股票代碼 / 投資清單"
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

              <label>回溯期間
                <select aria-label="回溯期間" value={lookback} onChange={(event) => {
                  const next = event.target.value
                  const start = next === 'custom' ? undefined : lookbackStartDate(form.end_date, Number(next))
                  setLookback(start ? next : 'custom')
                  if (start) setForm((current) => ({ ...current, start_date: start }))
                }}>
                  <option value="custom">自訂日期</option>
                  <option value="1">近 1 個月</option>
                  <option value="3">近 3 個月</option>
                  <option value="6">近 6 個月</option>
                  <option value="12">近 1 年</option>
                  <option value="36">近 3 年</option>
                  <option value="60">近 5 年</option>
                </select>
              </label>

              <label>
                開始日期
                <input
                  type="date"
                  value={form.start_date}
                  aria-invalid={Boolean(datesError)} aria-describedby={datesError ? 'backtest-dates-error' : undefined}
                  onChange={(event) => { setLookback('custom'); setForm((current) => ({ ...current, start_date: event.target.value })) }}
                />
              </label>

              <label>
                結束日期
                <input
                  type="date"
                  value={form.end_date}
                  aria-invalid={Boolean(datesError)} aria-describedby={datesError ? 'backtest-dates-error' : undefined}
                  onChange={(event) => {
                    const end = event.target.value
                    setForm((current) => ({ ...current, end_date: end,
                      start_date: lookback === 'custom' ? current.start_date : lookbackStartDate(end, Number(lookback)) ?? current.start_date }))
                  }}
                />
              </label>
              {datesError ? <p id="backtest-dates-error" role="alert">{datesError}</p> : null}

              <label>
                初始資金
                <input
                  type="number"
                  min={0}
                  step="any"
                  value={form.initial_cash}
                  aria-invalid={Boolean(cashError)} aria-describedby={cashError ? 'backtest-cash-error' : 'backtest-cash-hint'}
                  onWheel={(event) => event.currentTarget.blur()}
                  onChange={(event) => setForm((current) => ({ ...current, initial_cash: event.target.value }))}
                />
              </label>
              <p id="backtest-cash-hint">初始資金是預計投入的本金（新台幣），只用於本次回測；不會變更帳戶可用資金。</p>
              {cashError ? <p id="backtest-cash-error" role="alert">{cashError}</p> : null}

              <label>
                部位計算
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

            <section className="info-card" aria-label="本次試算條件">
              <h3>本次試算條件</h3>
              <p>預計投入本金：{cashError ? '尚未設定' : initialCash.toLocaleString('zh-TW', {
                style: 'currency', currency: 'TWD', maximumSignificantDigits: 21,
              })}</p>
              <p>回溯區間：{form.start_date || '未設定'} ～ {form.end_date || '未設定'}</p>
              <p>快捷期間以結束日期往前計算；實際可回測期間仍需通過資料檢查。</p>
              <p>「自動補齊」依策略往前取得暖機日線，逐月補缺並保存。只檢查已保存資料時不下載行情。</p>
              {candidateSource && <p>{useSaved ? '目前使用原精選快照。補齊會沿用表單另建研究。' : '已切換至補齊後的日線。這次試算獨立於原精選快照。'}</p>}
            </section>

            <div className="info-card">
              <strong>{selectedStrategyMeta?.title ?? '策略說明'}</strong>
              <p>{selectedStrategyMeta?.description}</p>
              <p>{selectedStrategyMeta?.execution_timing === 'next_market_open' ? '訊號在收盤判斷，隔日開盤成交。' : '訊號在當日收盤判斷並成交。'}</p>
              <p>
                {form.code.trim()
                  ? '本次回測會使用你手動輸入的股票清單。'
                  : defaultPoolPreview
                    ? `留空時使用本策略目前精選：${defaultPoolPreview}${defaultPoolCodes.length > 8 ? ' ...' : ''}`
                    : '目前沒有可用精選；可明確指定股票進行歷史研究，不會改用其他股票補足名額。'}
              </p>
              <p>最多同時持有 {form.max_open_positions} 檔標的。</p>
            </div>

            <div className="inline-actions">
              <label>
                <input type="checkbox" checked={form.portfolio_mode ?? false} disabled={!!candidateSource}
                  onChange={(event) => setForm((current) => ({ ...current, portfolio_mode: event.target.checked }))} />
                以投組模式回測
              </label>
              <button className="primary-button" type="button"
                onClick={() => {
                  setUseSaved(false)
                  preflightMutation.mutate({ payload: { ...preflightPayload, source_candidate_batch_id: undefined }, fill: true })
                }}
                disabled={!validPlan || preflightMutation.isPending || runBacktestMutation.isPending}>
                {candidateSource ? '另用補齊後的行情檢查' : '自動補齊並檢查'}
              </button>
              <button className="secondary-button" type="button"
                onClick={() => {
                  setUseSaved(!!candidateSource)
                  preflightMutation.mutate({ payload: { ...preflightPayload, source_candidate_batch_id: candidateSource?.batch_id }, fill: false })
                }}
                disabled={!validPlan || preflightMutation.isPending || runBacktestMutation.isPending}>
                {preflightMutation.isPending ? '檢查資料中…' : '檢查回測資料'}
              </button>
              <button
                className="primary-button"
                type="button"
                onClick={() => runBacktestMutation.mutate(preflightPayload)}
                disabled={runBacktestMutation.isPending || preflightMutation.isPending || !preflightReport?.can_run}
              >
                {runBacktestMutation.isPending ? '提交中…' : '開始回測'}
              </button>
              {runBacktestMutation.data ? <button className="secondary-button" type="button"
                disabled={runBacktestMutation.isPending || preflightMutation.isPending || !preflightReport?.can_run}
                onClick={() => {
                  startNewBacktestSubmission(activeUserId, backtestSubmissionIntent(preflightPayload))
                  runBacktestMutation.mutate(preflightPayload)
                }}>另建相同條件回測</button> : null}
            </div>

            {preflightMutation.isPending && <p role="status">{progress}</p>}
            {preflightMatchesForm && preflightMutation.data?.fills.map(fill => <div key={fill.code} className="info-card">
              <strong>{fill.code} 已補入 {fill.added} 筆日線</strong>
              <p>含暖機期間 {fill.required_start} ～ {fill.through}</p>
              {fill.before_listing > 0 && <p>上市前 {fill.before_listing} 個交易日沒有行情。</p>}
              {fill.remaining > 0 && <p role="alert">仍有 {fill.remaining} 個交易日缺少可用行情。請核對下方有效區間。{fill.unavailable_months.length > 0 && ` 來源未提供完整資料的月份有 ${fill.unavailable_months.join('、')}。`}</p>}
            </div>)}
            {defaultTargetsQuery.error ? <p className="error-text">{defaultTargetsQuery.error.message}</p> : null}
            {preflightMatchesForm && preflightError ? <p role="alert">{preflightError}</p> : null}
            {preflightMutation.data && !preflightMatchesForm ? <p>條件已變更，請重新檢查回測資料。</p> : null}
            {preflightReport ? <BacktestDataPreflight report={preflightReport} /> : <p>先檢查暖機、有效區間與缺漏，再開始回測。</p>}
            {runBacktestMutation.error ? <p className="error-text">{runBacktestMutation.error.message}</p> : null}
            {runBacktestMutation.data ? <p className="success-text">任務已提交，可由任務清單追蹤。</p> : null}
          </div>
        </Panel>

        </>}
        {(!local || resultOpen) && <Panel title={local ? '驗證結果' : '回測摘要'}>
          {selectedJobId && (!local || !selectedJobQuery.data || selectedJobQuery.error) ? <QueryStatus query={selectedJobQuery} label="回測任務詳情" /> : null}

          {local && highlightedResult && <>
            <ResultBrief result={highlightedResult} />
            {highlightedResult.result.timeline_version === 2
              ? <BacktestMarketChart key={highlightedResult.id} result={highlightedResult} ownerId={activeUserId} />
              : highlightedResult.is_portfolio && <BacktestEquityChart compact equityCurve={highlightedResult.result.equity_curve}
                trades={highlightedResult.result.trades} />}
          </>}
          {local && highlightedResult ? null : <>
          {selectedJobQuery.data ? <BacktestJobDetails job={selectedJobQuery.data}
            retry={() => retryJobMutation.mutate(selectedJobQuery.data.id)}
            retryNew={() => {
              startNewBacktestSubmission(activeUserId, 'retry:' + selectedJobQuery.data.id)
              retryJobMutation.mutate(selectedJobQuery.data.id)
            }}
            pending={retryJobMutation.isPending} error={retryJobError} /> : null}

          </>}
          {selectedBacktestId !== null && (!local || !highlightedResult || selectedResultQuery.error) ? <QueryStatus query={selectedResultQuery} label="回測詳情" /> : null}
          {resultId && selectedBacktestId === null ? <p role="alert">回測識別格式不正確。</p> : null}
          {highlightedResult ? (
            <div className="stack-form">


              <details className="lab-fold" open={!local || undefined}>
                <summary>模擬條件、資料版本與成交方式</summary>
              <div className="info-card">
                <strong>
                  {(local && coverageRules[highlightedResult.strategy_name]) || highlightedResult.strategy_name} / {targetSummary}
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


              </details>
              <details className="lab-fold" open={!local || undefined}>
                <summary>績效指標與基準比較</summary>
                <BacktestPerformanceReport result={highlightedResult} />
                <BacktestBenchmark result={highlightedResult} />
              </details>


            </div>
          ) : (
            !local && selectedBacktestId === null ? <div className="empty-card">執行回測或開啟歷史紀錄，即可查看摘要。</div> : null
          )}
        </Panel>}
      </div>
      {!local && <BacktestJobs ownerId={activeUserId} />}
      {!local && highlightedResult && !highlightedResult.is_portfolio && highlightedResult.result.timeline_version === 2 ? (
        <Panel title="回測權益曲線">
          <p className="muted-text">起始本金 → 每日開盤執行前一日訊號 → 收盤估值。成交只影響成交日以後的資產。</p>
          <BacktestEquityChart equityCurve={highlightedResult.result.equity_curve} trades={highlightedResult.result.trades} />
        </Panel>
      ) : null}


      {(!local || highlightedResult) && <details className="lab-fold" open={!local || undefined}>
        <summary>{highlightedResult?.is_portfolio ? local ? '' : '投組權益曲線與' : '價格圖與'}交易明細 {trades.length} 筆</summary>
      {(!local || !highlightedResult?.is_portfolio) && <Panel title={highlightedResult?.is_portfolio ? '投組權益曲線' : '回測價格圖'}>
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
      </Panel>}

      <Panel title="交易明細">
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
      </details>}
      {local && <details className="lab-fold"><summary>背景任務</summary><BacktestJobs ownerId={activeUserId} /></details>}
      {(!local || hasHistory || backtestsQuery.isError) && <details id="history" ref={history} className="lab-fold bt-history" open={!local || showHistory || undefined}>
        <summary>歷次驗證與比較</summary>

      <Panel title="回測紀錄">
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
            <div className="bt-history-row" key={item.id}>
            <label><input type="checkbox" aria-label={`加入比較：回測 #${item.id}`} checked={comparisonIds.includes(item.id)}
              disabled={!comparisonIds.includes(item.id) && comparisonIds.length >= 4}
              onChange={(event) => setComparisonIds((current) => event.target.checked ? [...current, item.id] : current.filter((id) => id !== item.id))} />加入比較</label>
            <button
              className={clsx('signal-item signal-item-button', item.id === highlightedResult?.id && 'signal-item-button--active')}
              key={item.id}
              type="button"
              onClick={() => {
                const context = new URLSearchParams()
                if (local) {
                  context.set('candidate_strategy', item.strategy_name)
                  if (!item.is_portfolio) context.set('symbol', item.stock_code)
                }
                if ((searchParams.has('symbol') || searchParams.has('candidate_code')) && !item.is_portfolio) context.set('symbol', item.stock_code)
                navigate(withResearchContext(`/backtests/${item.id}${beforeId ? `?before_id=${beforeId}` : ''}`, context, item.experiment?.source_candidate))
              }}
            >
              <div>
                <p>回測 #{item.id}</p>
                <strong>
                  {(local && coverageRules[item.strategy_name]) || item.strategy_name} / {summarizeTarget(item)}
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

      </details>}
    </div>
  )
}
